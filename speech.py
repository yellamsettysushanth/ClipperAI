"""Speech recognition and translation. Everything runs on this computer."""
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import subtitles

FF = os.getenv("CLIPPER_FFMPEG", "ffmpeg")
RATE = 16000
# Label, model for processors and NVIDIA cards, model for Apple chips.
QUALITY = {
    "accurate": ("Accurate (recommended)", "large-v3-turbo", "mlx-community/whisper-large-v3-turbo"),
    "fast": ("Fastest", "small", "mlx-community/whisper-small-mlx"),
    "best": ("Most accurate, slowest", "large-v3", "mlx-community/whisper-large-v3-mlx"),
}
LANGUAGES = dict(
    en="English", hi="Hindi", te="Telugu", ta="Tamil", kn="Kannada", ml="Malayalam", mr="Marathi", bn="Bengali", gu="Gujarati",
    pa="Punjabi", ur="Urdu", ne="Nepali", si="Sinhala", sa="Sanskrit", sd="Sindhi", **{"as": "Assamese"},
    af="Afrikaans", sq="Albanian", am="Amharic", ar="Arabic", hy="Armenian", az="Azerbaijani", ba="Bashkir", eu="Basque",
    be="Belarusian", bs="Bosnian", br="Breton", bg="Bulgarian", yue="Cantonese", ca="Catalan", zh="Chinese", hr="Croatian",
    cs="Czech", da="Danish", nl="Dutch", et="Estonian", fo="Faroese", fi="Finnish", fr="French", gl="Galician", ka="Georgian",
    de="German", el="Greek", ht="Haitian Creole", ha="Hausa", haw="Hawaiian", he="Hebrew", hu="Hungarian", **{"is": "Icelandic"},
    id="Indonesian", it="Italian", ja="Japanese", jw="Javanese", kk="Kazakh", km="Khmer", ko="Korean", lo="Lao", la="Latin",
    lv="Latvian", ln="Lingala", lt="Lithuanian", lb="Luxembourgish", mk="Macedonian", mg="Malagasy", ms="Malay", mt="Maltese",
    mi="Maori", mn="Mongolian", my="Myanmar (Burmese)", no="Norwegian", nn="Norwegian Nynorsk", oc="Occitan", ps="Pashto",
    fa="Persian", pl="Polish", pt="Portuguese", ro="Romanian", ru="Russian", sr="Serbian", sn="Shona", sk="Slovak",
    sl="Slovenian", so="Somali", es="Spanish", su="Sundanese", sw="Swahili", sv="Swedish", tl="Tagalog (Filipino)", tg="Tajik",
    tt="Tatar", th="Thai", bo="Tibetan", tr="Turkish", tk="Turkmen", uk="Ukrainian", uz="Uzbek", vi="Vietnamese", cy="Welsh",
    yi="Yiddish", yo="Yoruba")
# The model writes these scripts with many small pieces and runs out of room in a long stretch, dropping words.
# They are heard in shorter stretches, and the small model is not good enough for them.
DENSE = {"hi", "te", "ta", "kn", "ml", "mr", "bn", "gu", "pa", "ur", "ne", "si", "sa", "sd", "as", "my", "km", "lo", "th", "bo", "am", "ka", "hy"}


def _stretch(language):
    """Seconds of speech to hear at once, from tests on real recordings."""
    if language not in DENSE:
        return None
    return 15 if language in ("hi", "mr", "ne", "sa", "ur", "sd", "ta") else 10


TRANSLATOR = "Nextcloud-AI/madlad400-3b-mt-ct2-int8"
# The translation model uses a few different codes.
TRANSLATION_CODES = dict(jw="jv", tl="fil", nn="no")
TARGETS = {code: name for code, name in LANGUAGES.items() if code != "yue"}


# ---------- audio ----------
def samples(source, start=0, length=None):
    """Read speech straight into memory, ready for recognition."""
    import numpy
    args = [FF, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", str(start), "-i", str(source)]
    if length is not None:
        args += ["-t", str(length)]
    run = subprocess.run([*args, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True)
    if run.returncode:
        raise RuntimeError(run.stderr.decode("utf-8", "replace")[-2000:])
    return level(numpy.frombuffer(run.stdout, numpy.int16).astype(numpy.float32)/32768)


def level(audio, target=.08):
    """Even out loud and quiet voices. Without this, quiet speakers are skipped."""
    import numpy as np
    hop, half = RATE//2, RATE*2
    gains = []
    for at in range(0, len(audio), hop):
        power = np.sort(audio[max(0, at-half):at+half]**2)
        voice = float(np.sqrt(power[-max(1, len(power)//4):].mean()))
        gains.append(min(20, max(.5, target/voice)) if voice > 8e-4 else 1)
    if not gains:
        return audio
    out = np.empty_like(audio)
    # Work in blocks so a recording of many hours does not need a second full-size copy.
    for at in range(0, len(audio), RATE*600):
        spot = np.arange(at, min(len(audio), at+RATE*600))
        out[spot] = np.clip(audio[spot]*np.interp(spot, np.arange(len(gains))*hop, gains), -1, 1)
    return out


# ---------- choosing the fastest safe hardware ----------
def _state_file():
    import engine
    return engine.ROOT/"hardware.json"


def _state():
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mark(name, value):
    state = _state()
    state[name] = [value, time.time()]
    _state_file().write_text(json.dumps(state), encoding="utf-8")


def _possible(name):
    if name == "apple":
        return sys.platform == "darwin" and platform.machine() == "arm64" and importlib.util.find_spec("mlx_whisper") is not None
    if name == "nvidia":
        _find_nvidia_libraries()
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    return True


def _find_nvidia_libraries():
    """Windows does not search pip packages for the libraries NVIDIA cards need."""
    if sys.platform != "win32" or getattr(_find_nvidia_libraries, "done", False):
        return
    _find_nvidia_libraries.done = True
    for package in ("cublas", "cudnn"):
        folder = Path(sys.prefix)/"Lib"/"site-packages"/"nvidia"/package/"bin"
        if folder.is_dir():
            os.add_dll_directory(str(folder))
            os.environ["PATH"] = str(folder)+os.pathsep+os.environ["PATH"]


def _usable(name, model):
    """Try a graphics chip once on silence. A crash or an error sends later runs to the processor."""
    if name == "processor":
        return True
    result, when = _state().get(name, ["", 0])
    if result == "ok":
        return True
    if result and time.time()-when < 7*86400:
        return False
    try:
        if not _possible(name):
            return False
        import numpy
        _mark(name, "trying")
        list(_segments(name, model, numpy.zeros(RATE, numpy.float32), "en", ""))
        _mark(name, "ok")
        return True
    except Exception:
        _mark(name, "failed")
        return False


def hardware():
    for name, label in (("apple", "Apple graphics chip"), ("nvidia", "NVIDIA graphics card")):
        if _state().get(name, [""])[0] == "ok":
            return label
    return "processor"


# ---------- recognition ----------
_loaded = {}
_download = threading.Lock()


def fetch(quality="accurate"):
    """Download the speech model once, before it is needed."""
    from huggingface_hub import snapshot_download
    from faster_whisper.utils import download_model
    _, model, apple = QUALITY[quality]
    with _download:
        if _possible("apple") and _state().get("apple", ["ok"])[0] == "ok":
            return snapshot_download(apple)
        return download_model(model)


def _whisper(device, model):
    key = (device, model)
    if key not in _loaded:
        from faster_whisper import WhisperModel
        # Keep one model in memory at a time.
        _loaded.clear()
        _loaded[key] = WhisperModel(model, device="cuda" if device == "nvidia" else "cpu",
                                    compute_type="int8_float16" if device == "nvidia" else "int8", cpu_threads=os.cpu_count() or 4)
    return _loaded[key]


def _detect(model, audio):
    """Decide the language from several moments, not only the opening seconds."""
    return model.detect_language(audio, vad_filter=True, language_detection_segments=4)[0]


def _pieces(audio, limit=RATE*120):
    """Stretches of speech, cut only at pauses, so silence is never transcribed."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    out = []
    for part in get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=700, speech_pad_ms=400, max_speech_duration_s=min(60, limit/RATE))):
        if out and part["end"]-out[-1][0] <= limit and part["start"]-out[-1][1] < RATE*4:
            out[-1][1] = part["end"]
        else:
            out.append([part["start"], part["end"]])
    return out


def _segments(device, quality, audio, language, hint):
    """Yield (start, end, text, confidence, words, language)."""
    if language in DENSE and quality == "fast":
        quality = "accurate"
    _, model, apple = QUALITY[quality]
    if device == "apple":
        import mlx_whisper
        silent = not audio.any()
        if not silent and not language:
            pieces = _pieces(audio, RATE*30)[:4]
            found = [mlx_whisper.transcribe(audio[a:b], path_or_hf_repo=apple, condition_on_previous_text=False, verbose=None)["language"] for a, b in pieces]
            language = max(set(found), key=found.count) if found else None
        for begin, end in [[0, len(audio)]] if silent else _pieces(audio, RATE*(_stretch(language) or 120)):
            result = mlx_whisper.transcribe(audio[begin:end], path_or_hf_repo=apple, language=language or None, word_timestamps=True,
                                            condition_on_previous_text=False, initial_prompt=hint or None, verbose=None)
            language = language or result["language"]
            shift = begin/RATE
            for s in result["segments"]:
                yield (s["start"]+shift, s["end"]+shift, s["text"], s["avg_logprob"],
                       [(w["start"]+shift, w["end"]+shift, w["word"], w["probability"]) for w in s.get("words", [])], language)
        return
    from faster_whisper import BatchedInferencePipeline
    whisper = _whisper(device, model)
    if not language and audio.any():
        language = _detect(whisper, audio)
    if language in DENSE and quality == "fast":
        yield from _segments(device, "accurate", audio, language, hint)
        return
    stretch = dict(chunk_length=_stretch(language), vad_parameters=dict(max_speech_duration_s=_stretch(language))) if language in DENSE else {}
    found, info = BatchedInferencePipeline(whisper).transcribe(
        audio, batch_size=16 if device == "nvidia" else 8, beam_size=5 if quality == "best" else 1, language=language or None,
        vad_filter=True, word_timestamps=True, without_timestamps=False, hotwords=hint or None, **stretch)
    for s in found:
        yield s.start, s.end, s.text, s.avg_logprob, [(w.start, w.end, w.word, w.probability) for w in s.words or []], info.language


def transcribe(source, start=0, length=None, quality="accurate", language="", hint="", progress=None):
    """Return subtitle cues and the spoken language."""
    audio = samples(source, start, length)
    if quality not in QUALITY:
        quality = "accurate"
    total = max(1, len(audio)/RATE)
    error = None
    for device in ("apple", "nvidia", "processor"):
        if not _usable(device, quality):
            continue
        cues, spoken = [], language
        try:
            for begin, end, text, confidence, words, spoken in _segments(device, quality, audio, language, hint):
                # A phrase repeated over and over is a recognition fault, not speech.
                if text.strip() and not _stuck(text):
                    # Words the model was unsure about are pointed out for checking.
                    doubt = [[a, w.strip()] for a, _, w, sure in words if sure < .35 and len(w.strip()) > 2]
                    cues.append(subtitles.cue(begin, end, text, confidence, [w[:3] for w in words], doubt))
                if progress:
                    progress(min(1, end/total))
            return cues, spoken
        except Exception as exc:
            error = exc
            _loaded.clear()
    raise RuntimeError("Speech recognition failed: "+str(error))


def _stuck(text):
    words = text.split()
    return len(words) >= 12 and len(set(words)) <= max(2, len(words)//8)


# ---------- translation ----------
def sentences(cues):
    """Join recognised pieces into whole sentences, which translate far better than fragments."""
    out = []
    for word_cue in cues:
        for start, end, text in word_cue["words"]:
            last = out[-1] if out else None
            if (last is None or re.search(r"[.!?…。！？।॥؟]['\"”’)]*$", last[2]) or start-last[1] > 1.2 or len(last[2]) > 220):
                out.append([start, end, text.strip()])
            else:
                joined = text if text[:1].isspace() or not last[2].isascii() and not text.isascii() and not _spaced(word_cue["text"]) else " "+text
                last[1], last[2] = end, last[2]+joined
    return [subtitles.cue(a, b, t) for a, b, t in out if t]


def _spaced(text):
    return " " in text


_translator = None


def translate(cues, target, progress=None):
    """Translate cues with an offline model. Times come from the spoken sentences."""
    global _translator
    if target not in LANGUAGES:
        raise ValueError("Choose a language to translate into.")
    import ctranslate2
    from huggingface_hub import snapshot_download
    from sentencepiece import SentencePieceProcessor
    if _translator is None:
        # Speech and translation models are both large, so hold only one.
        _loaded.clear()
        folder = Path(snapshot_download(TRANSLATOR))
        _find_nvidia_libraries()
        device = "cuda" if _state().get("nvidia", [""])[0] == "ok" else "cpu"
        _translator = (ctranslate2.Translator(str(folder), device=device, compute_type="int8", intra_threads=os.cpu_count() or 4),
                       SentencePieceProcessor(model_file=str(folder/"spiece.model")))
    model, pieces = _translator
    tag = f"<2{TRANSLATION_CODES.get(target, target)}>"
    if pieces.piece_to_id(tag) == pieces.unk_id():
        raise ValueError(f"Translation into {LANGUAGES[target]} is not available.")
    whole = sentences(cues)
    out = []
    for at in range(0, len(whole), 16):
        group = whole[at:at+16]
        answers = model.translate_batch([pieces.encode(f"{tag} {c['text']}", out_type=str) for c in group], beam_size=2,
                                        max_batch_size=1024, batch_type="tokens", no_repeat_ngram_size=4, max_decoding_length=256)
        for c, answer in zip(group, answers):
            text = pieces.decode(answer.hypotheses[0]).strip()
            if text:
                out.append(subtitles.cue(c["start"], c["end"], text, c["conf"]))
        if progress:
            progress(min(1, (at+16)/len(whole)))
    return out


def release():
    """Free the translation model once a job is done with it."""
    global _translator
    _translator = None
