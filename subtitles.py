"""Subtitle styling, on-screen rendering files, and YouTube-ready SRT/VTT tracks."""
import html
import json
import math
import re
import shutil
import subprocess
import textwrap
import uuid
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "fonts"
# These ship with macOS and Windows. Everything in the fonts folder travels with the app.
SYSTEM_FONTS = ["Arial", "Comic Sans MS", "Courier New", "Georgia", "Impact", "Verdana"]
POSITIONS = {"Top": 10, "Upper third": 28, "Middle": 50, "Lower third": 76, "Bottom": 90}
ALIGNMENTS = {"Left": 5, "Center": 50, "Right": 95}
ANIMATIONS = ["None", "Fade", "Pop", "Glide"]
HIGHLIGHTS = {"Color": "Color the spoken word", "Box": "Box behind the spoken word", "Pop": "Enlarge the spoken word",
              "Fill": "Fill words in as they are spoken"}
# Width and height ratio, then whether the picture is cropped to fill it.
LAYOUTS = {"Original shape": None, "Full frame": (9, 16, False), "Center crop": (9, 16, True), "Portrait 4:5": (4, 5, False),
           "Square 1:1": (1, 1, False), "Wide 16:9": (16, 9, False)}
LAYOUT_NAMES = {"Original shape": "Same as my video", "Full frame": "Vertical 9:16, whole picture", "Center crop": "Vertical 9:16, cropped to fill",
                "Portrait 4:5": "Instagram portrait 4:5", "Square 1:1": "Square 1:1", "Wide 16:9": "Wide 16:9"}
OUTPUTS = {"both": "On the video + YouTube subtitle file", "burn": "On the video only",
           "file": "YouTube subtitle file only (viewers turn it on or off)"}

# Sizes are pixels on a 720-wide vertical video and scale with other sizes.
DEFAULT = dict(font="Arial", size=71, bold=False, italic=False, uppercase=False, spacing=0,
               color="#FFFFFF", outline_color="#000000", outline=9, shadow=0,
               box=False, box_color="#000000", box_opacity=70,
               position="Bottom", align="Center", x=50, y=90,
               words=0, highlight=False, highlight_style="Color", highlight_color="#FFE14D", animation="None", output="both")
PRESETS = {
    "Classic": {},
    "Bold": dict(size=98, bold=True, outline=13, shadow=4, position="Lower third"),
    "Yellow": dict(size=89, bold=True, color="#FFFF00", outline=13, position="Lower third"),
    "Minimal": dict(size=62, outline=0, position="Lower third"),
    "Boxed": dict(font="Poppins", size=62, bold=True, outline=0, box=True, position="Lower third"),
    "Word highlight": dict(font="Montserrat", size=76, bold=True, uppercase=True, outline=8, words=4,
                           highlight=True, position="Lower third"),
    "Boxed word": dict(font="Poppins", size=72, bold=True, outline=5, words=5, highlight=True, highlight_style="Box",
                       highlight_color="#7C3AED", position="Lower third"),
    "Karaoke": dict(font="Montserrat", size=72, bold=True, outline=7, words=6, highlight=True, highlight_style="Fill",
                    highlight_color="#4ADE80", position="Lower third"),
    "Comic": dict(font="Bangers", size=92, spacing=2, outline=9, shadow=5, words=4, animation="Pop", position="Lower third"),
    "Headline": dict(font="Anton", size=92, uppercase=True, outline=6, words=3, position="Middle"),
}
LIMITS = dict(size=(20, 160), spacing=(0, 20), outline=(0, 20), shadow=(0, 15), box_opacity=(0, 100),
              x=(15, 85), y=(5, 95), words=(0, 12))
CHOICES = dict(position=[*POSITIONS, "Custom"], align=list(ALIGNMENTS), animation=ANIMATIONS, output=list(OUTPUTS), highlight_style=list(HIGHLIGHTS))


def resolve(preset="Classic", custom=None):
    """Merge preset and saved choices, ignoring anything invalid."""
    style = {**DEFAULT, **PRESETS.get(preset, {})}
    for key, value in (custom or {}).items():
        if key in LIMITS and isinstance(value, (int, float)):
            low, high = LIMITS[key]
            style[key] = max(low, min(high, value))
        elif key in CHOICES and value in CHOICES[key]:
            style[key] = value
        elif key in ("color", "outline_color", "box_color", "highlight_color") and re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
            style[key] = value
        elif key in ("bold", "italic", "uppercase", "box", "highlight"):
            style[key] = bool(value)
        elif key == "font" and str(value).strip():
            style[key] = re.sub(r"[,\r\n{}\\]", "", str(value)).strip() or DEFAULT["font"]
    return style


# ---------- fonts ----------
def font_family(path):
    from fontTools.ttLib import TTFont
    with TTFont(str(path), lazy=True) as font:
        name = font["name"].getDebugName(1)
    if not name:
        raise ValueError("This font file has no name inside it.")
    return name


def install_fonts(root):
    folder = Path(root) / "fonts"
    folder.mkdir(exist_ok=True)
    for source in BUNDLED.glob("*.ttf"):
        if not (folder / source.name).exists():
            shutil.copyfile(source, folder / source.name)
    return folder


def fonts(root):
    found = set(SYSTEM_FONTS)
    for path in install_fonts(root).iterdir():
        if path.suffix.lower() in (".ttf", ".otf"):
            try:
                found.add(font_family(path))
            except Exception:
                continue
    return sorted(found)


def add_font(root, filename, data):
    suffix = Path(filename).suffix.lower()
    if suffix not in (".ttf", ".otf"):
        raise ValueError("Choose a .ttf or .otf font file.")
    folder = install_fonts(root)
    temp = folder / (uuid.uuid4().hex + ".part")
    temp.write_bytes(data)
    try:
        family = font_family(temp)
        temp.replace(folder / (re.sub(r"[^A-Za-z0-9_-]+", "-", Path(filename).stem) + suffix))
    except ValueError:
        raise
    except Exception:
        raise ValueError("That file could not be read as a font.")
    finally:
        temp.unlink(missing_ok=True)
    return family


# ---------- cues ----------
# A cue is {start, end, text, conf, words}. Words are [start, end, text], where the
# text keeps its leading space so languages without spaces also join correctly.
def estimate_words(start, end, text):
    tokens = re.findall(r"\s*\S+", text.strip())
    total = sum(len(t) for t in tokens) or 1
    out, at = [], start
    for i, token in enumerate(tokens):
        stop = at + (end-start)*len(token)/total
        out.append([at, stop, token if i == 0 else " "+token.strip()])
        at = stop
    return out


def cue(start, end, text, conf=0, words=None, doubt=None):
    text = " ".join(str(text).split())
    words = [list(w) for w in words or [] if str(w[2]).strip()]
    return dict(start=float(start), end=float(end), text=text, conf=conf,
                words=words or estimate_words(float(start), float(end), text), doubt=doubt or [])


def retext(old, text):
    """Change wording. Keep spoken word times when the word count still matches."""
    text = " ".join(str(text).split())
    if text == old["text"]:
        return old
    tokens = text.split()
    if len(tokens) == len(old["words"]):
        words = [[a, b, (" " if i else "")+t] for i, ((a, b, _), t) in enumerate(zip(old["words"], tokens))]
        return dict(old, text=text, words=words, doubt=[])
    return cue(old["start"], old["end"], text, old["conf"])


def shift(cues, offset, length):
    """Move cues by offset seconds and keep the part inside 0..length."""
    out = []
    for c in cues:
        words = [[max(0, a+offset), min(length, b+offset), t] for a, b, t in c["words"] if b+offset > 0 and a+offset < length]
        if not words or c["end"]+offset <= 0 or c["start"]+offset >= length:
            continue
        text = c["text"] if len(words) == len(c["words"]) else "".join(w[2] for w in words).strip()
        out.append(dict(c, start=max(0, c["start"]+offset), end=min(length, c["end"]+offset), text=text, words=words,
                        doubt=[[a+offset, t] for a, t in c.get("doubt", [])]))
    return out


def apply_edits(originals, table):
    """Apply edited rows [{start, end, text}] on top of the transcribed cues."""
    by_time = {(round(c["start"], 2), round(c["end"], 2)): c for c in originals}
    out = []
    for row in table:
        text = " ".join(str(row.get("text") or "").split())
        start, end = row.get("start"), row.get("end")
        if not text:
            continue
        if any(v is None or not math.isfinite(float(v)) for v in (start, end)):
            raise ValueError(f'Add a start and end time for "{text[:40]}".')
        if float(start) < 0 or float(end) <= float(start):
            raise ValueError(f'The end time must be after the start time for "{text[:40]}".')
        old = by_time.get((round(float(start), 2), round(float(end), 2)))
        out.append(retext(old, text) if old else cue(start, end, text))
    return sorted(out, key=lambda c: c["start"])


SENTENCE_END = re.compile(r"[.!?…。！？।॥؟][\"'”’)]*$")
CLAUSE_END = re.compile(r"[,;:،、，；：][\"'”’)]*$")


def split(cues, max_words=0, max_chars=84):
    """Break speech into readable captions at sentence ends, pauses and commas."""
    out = []
    size = lambda group: sum(len(w[2]) for w in group)
    for c in cues:
        groups = []
        for word in c["words"]:
            group = groups[-1] if groups else []
            full = size(group)+len(word[2]) > max_chars+1 or (max_words and len(group) >= max_words)
            pause = group and word[0]-group[-1][1] > .7
            ended = group and SENTENCE_END.search(group[-1][2]) and (max_words or size(group) >= min(24, max_chars//2))
            if not group or full or pause or ended:
                if full and not (pause or ended or max_words):
                    # Prefer to turn the page after a comma in the second part of the line.
                    for i in range(len(group)-1, len(group)//2, -1):
                        if CLAUSE_END.search(group[i-1][2]):
                            groups.append(group[i:])
                            del group[i:]
                            break
                    else:
                        groups.append([])
                else:
                    groups.append([])
            groups[-1].append(word)
        # Avoid leaving a single leftover word on screen by itself.
        if len(groups) > 1 and len(groups[-1]) == 1 and len(groups[-2]) > 2 and not SENTENCE_END.search(groups[-2][-1][2]):
            groups[-1].insert(0, groups[-2].pop())
        for i, group in enumerate(groups):
            out.append(dict(c, start=c["start"] if i == 0 else group[0][0],
                            end=c["end"] if i == len(groups)-1 else group[-1][1],
                            text="".join(w[2] for w in group).strip(), words=group,
                            doubt=[d for d in c.get("doubt", []) if group[0][0]-.001 <= d[0] <= group[-1][0]+.001]))
    out.sort(key=lambda c: c["start"])
    for a, b in zip(out, out[1:]):
        # Close tiny gaps so captions do not flicker, and never overlap.
        a["end"] = b["start"] if b["start"]-a["end"] < .35 else a["end"]
    return [c for c in out if c["end"]-c["start"] > .02]


def spread(lines, length):
    """Place typed lines across a video, giving longer lines more time."""
    lines = [" ".join(line.split()) for line in lines if line.strip()]
    total = sum(len(line)+12 for line in lines) or 1
    out, at = [], 0
    for line in lines:
        stop = at+length*(len(line)+12)/total
        out.append(cue(round(at, 2), round(stop, 2), line))
        at = stop
    return out


def read_file(data):
    """Read an uploaded .srt or .vtt file."""
    for code in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(code)
            break
        except UnicodeError:
            continue
    time_code = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
    seconds = lambda p: int(p[0] or 0)*3600+int(p[1])*60+int(p[2])+int(p[3].ljust(3, "0"))/1000
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            if m := re.match(rf"\s*{time_code}\s*-->\s*{time_code}", line):
                start, end = seconds(m.groups()[:4]), seconds(m.groups()[4:])
                words = html.unescape(re.sub(r"<[^>]*>|\{\\[^}]*\}", "", " ".join(lines[i+1:])))
                if words.strip() and end > start:
                    cues.append(cue(start, end, words))
                break
    if not cues:
        raise ValueError("No timed subtitles were found in this file. Choose an .srt or .vtt file.")
    return sorted(cues, key=lambda c: c["start"])


# ---------- YouTube subtitle files ----------
def clock(t, mark):
    ms = round(max(0, t)*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}{mark}{ms%1000:03}"


def youtube_cues(cues):
    """At most two lines of about 42 characters, shown for a second where there is room."""
    cues = split(cues, 0, 80)
    for i, c in enumerate(cues):
        limit = cues[i+1]["start"] if i+1 < len(cues) else c["end"]
        c["end"] = min(max(c["end"], c["start"]+1), max(limit, c["end"]))
        lines = textwrap.wrap(c["text"], 42)
        if len(lines) == 2:
            balanced = textwrap.wrap(c["text"], min(42, len(c["text"])//2+6))
            lines = balanced if len(balanced) == 2 else lines
        c["lines"] = lines
    return cues


def write_tracks(cues, folder, name="captions"):
    ready = youtube_cues(cues)
    srt = "\n".join(f"{i}\n{clock(c['start'],',')} --> {clock(c['end'],',')}\n"+"\n".join(c["lines"])+"\n" for i, c in enumerate(ready, 1))
    escape = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    vtt = "WEBVTT\n\n"+"\n".join(f"{clock(c['start'],'.')} --> {clock(c['end'],'.')}\n"+"\n".join(map(escape, c["lines"]))+"\n" for c in ready)
    paragraphs, last = [], None
    for c in cues:
        if last is None or c["start"]-last > 2:
            paragraphs.append([])
        paragraphs[-1].append(c["text"])
        last = c["end"]
    (Path(folder)/f"{name}.srt").write_text(srt, encoding="utf-8")
    (Path(folder)/f"{name}.vtt").write_text(vtt, encoding="utf-8")
    (Path(folder)/f"{name}.txt").write_text("\n\n".join(" ".join(p) for p in paragraphs)+"\n", encoding="utf-8")


# ---------- on-screen subtitles ----------
def ass_color(value, opacity=100):
    r, g, b = value[1:3], value[3:5], value[5:7]
    return f"&H{round(255*(100-opacity)/100):02X}{b}{g}{r}".upper()


def ass_time(t):
    cs = round(max(0, t)*100)
    return f"{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}"


def ass_text(text, style):
    text = text.replace("{", "(").replace("}", ")").replace("\\", "\\\u2060")
    return text.upper() if style["uppercase"] else text


def build_ass(cues, style, width, height):
    # Wide videos get smaller lettering than phone-shaped ones.
    scale = min(width, height)/720*(.72 if width > height else 1)
    size = style["size"]*scale
    custom = style["position"] == "Custom"
    x = style["x"] if custom else ALIGNMENTS[style["align"]]
    y = style["y"] if custom else POSITIONS[style["position"]]
    column = 2 if custom else {"Left": 1, "Center": 2, "Right": 3}[style["align"]]
    row = 0 if y > 66 else 3 if y >= 34 else 6
    # Wrap inside the frame even when the text is centered away from the middle.
    room = 2*min(x, 100-x)-6 if column == 2 else 90
    edge = round(width*(100-room)/200)
    word_box = style["highlight"] and style["highlight_style"] == "Box"
    box = style["box"] and not word_box
    border = 4 if box else 1
    shadow = max(6, size*.22) if box else style["shadow"]*scale
    back = ass_color(style["box_color"], style["box_opacity"]) if box else ass_color("#000000", 65)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{style['font']},{size:.1f},{ass_color(style['color'])},{ass_color(style['color'])},{ass_color(style['outline_color'])},{back},{-int(style['bold'])},{-int(style['italic'])},0,0,100,100,{style['spacing']*scale:.1f},0,{border},{style['outline']*scale:.1f},{shadow:.1f},{column+row},{edge},{edge},0,1
Style: Box,{style['font']},{size:.1f},&HFFFFFFFF,&HFFFFFFFF,{ass_color(style['highlight_color'])},&HFFFFFFFF,{-int(style['bold'])},{-int(style['italic'])},0,0,100,100,{style['spacing']*scale:.1f},0,3,{max(3, size*.09):.1f},0,{column+row},{edge},{edge},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    grow = 1.12 if style["highlight"] and style["highlight_style"] == "Pop" else 1
    per_line = width*room/100/grow/(size*(.52 if style["uppercase"] else .44)+style["spacing"]*scale)
    shown = split(cues, style["words"], max(12, min(84, int(per_line*2))))
    left, top = width*x/100, height*y/100
    place = f"\\pos({left:.0f},{top:.0f})"
    normal, active = (f"{{\\c{ass_color(style[k])[:2]+ass_color(style[k])[4:]}&}}" for k in ("color", "highlight_color"))
    lines = []
    for c in shown:
        steps = [(c["start"], c["end"], None)]
        if style["highlight"]:
            starts = [c["start"]]+[min(max(w[0], c["start"]), c["end"]) for w in c["words"][1:]]+[c["end"]]
            steps = [(starts[i], starts[i+1], i) for i in range(len(c["words"])) if starts[i+1]-starts[i] >= .01]
        for n, (a, b, chosen) in enumerate(steps):
            first, last = n == 0, n == len(steps)-1
            effect = ""
            spot = place
            if style["animation"] == "Glide":
                if first:
                    spot = f"\\move({left:.0f},{top+size*.5:.0f},{left:.0f},{top:.0f},0,160)"
                    effect = "\\fad(120,0)"
            elif style["animation"] == "Fade":
                effect = f"\\fad({120*first},{100*last})" if first or last else ""
            elif style["animation"] == "Pop" and first:
                effect = "\\fscx70\\fscy70\\t(0,90,\\fscx108\\fscy108)\\t(90,150,\\fscx100\\fscy100)"
            if chosen is None:
                text = ass_text(c["text"], style)
            else:
                words = [ass_text(w[2], style) for w in c["words"]]
                words[0] = words[0].lstrip()
                gaps = [w[:len(w)-len(w.lstrip())] for w in words]
                words = [w.lstrip() for w in words]
                look = style["highlight_style"]
                if word_box:
                    # A hidden copy of the line carries only the box, so words never move.
                    hidden = [f"{{\\3a&H{'00' if i == chosen else 'FF'}&}}{w}{{\\3a&HFF&}}" for i, w in enumerate(words)]
                    lines.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Box,,0,0,0,,{{\\3a&HFF&{spot}{effect}}}"+"".join(g+w for g, w in zip(gaps, hidden)))
                elif look == "Fill":
                    words[0] = active+words[0]
                    words[chosen] += normal
                elif look == "Pop":
                    words[chosen] = active+"{\\fscx112\\fscy112}"+words[chosen]+"{\\fscx100\\fscy100}"+normal
                else:
                    words[chosen] = active+words[chosen]+normal
                text = "".join(g+w for g, w in zip(gaps, words))
            lines.append(f"Dialogue: 1,{ass_time(a)},{ass_time(b)},Main,,0,0,0,,{{{spot}{effect}}}{text}")
    return head+"\n".join(lines)+"\n"


# ---------- video shape ----------
def probe(file):
    """Displayed width and height, then audio and video codec names. No audio gives an empty name."""
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(file)], encoding="utf-8", errors="replace"))
    video = next((s for s in info["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    sound = next((s.get("codec_name", "unknown") for s in info["streams"] if s["codec_type"] == "audio"), "")
    if not video:
        if not sound:
            raise ValueError("This file has no video or sound.")
        return 0, 0, sound, ""
    width, height = video["width"], video["height"]
    ratio = re.fullmatch(r"(\d+):(\d+)", video.get("sample_aspect_ratio", ""))
    if ratio and int(ratio[1]) and int(ratio[2]):
        width = width*int(ratio[1])/int(ratio[2])
    turn = next((s["rotation"] for s in video.get("side_data_list", []) if "rotation" in s), 0)
    if round(abs(float(turn))) % 180 == 90:
        width, height = height, width
    return width, height, sound, video.get("codec_name", "")


def frame(file, layout, full=False):
    """Output size and the filter that reaches it. Full keeps the best resolution. Sound-only files get a plain background."""
    w, h = probe(file)[:2]
    if not w:
        w, h = (1920, 1080) if full else (1280, 720)
        if not LAYOUTS.get(layout):
            return w, h, "setsar=1"
    shape = LAYOUTS.get(layout)
    if not shape:
        fit = 1 if full else min(1, 1920/max(w, h), 1080/min(w, h))
        w, h = (max(2, round(v*fit/2)*2) for v in (w, h))
        return w, h, f"scale={w}:{h},setsar=1"
    short = 1080 if full else 720
    a, b, crop = shape
    w, h = (round(v*short/min(a, b)/2)*2 for v in (a, b))
    if crop:
        return w, h, f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    return w, h, f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x15151b,setsar=1"


def with_logo(shape, logo, width, height, video=0, image=1):
    """Filter that places a logo, ready for subtitles to follow."""
    size = max(16, round(min(width, height)*max(3, min(60, logo.get("size", 15)))/100/2)*2)
    gap = round(min(width, height)*.04)
    x = gap if "left" in logo.get("corner", "") else f"W-w-{gap}"
    y = gap if "Top" in logo.get("corner", "") else f"H-h-{gap}"
    alpha = max(10, min(100, logo.get("opacity", 100)))/100
    return (f"[{video}:v:0]{shape}[base];[{image}:v:0]format=rgba,scale={size}:{size}:force_original_aspect_ratio=decrease,"
            f"colorchannelmixer=aa={alpha}[logo];[base][logo]overlay={x}:{y}")


def preview(root, ffmpeg, style, layout="Full frame", source=None, at=0, text="Your subtitles will look like this", wide=False, logo=None):
    """A still made by the same renderer as the finished video."""
    folder = Path(root)/"subtitle-preview"
    folder.mkdir(exist_ok=True)
    install_fonts(root)
    if source:
        width, height, shape = frame(source, layout)
        media = ["-ss", str(at), "-i", str(source)]
        if not probe(source)[0]:
            media = ["-f", "lavfi", "-i", f"color=c=0x15151b:s={width}x{height}:d=1"]
    else:
        ratio = LAYOUTS.get(layout) or ((16, 9) if wide else (9, 16))
        width, height = (round(v*720/min(ratio[:2])/2)*2 for v in ratio[:2])
        shape = "null"
        media = ["-f", "lavfi", "-i", f"gradients=s={width}x{height}:c0=0x5b7a8c:c1=0x26303a:x0=0:y0=0:x1={width}:y1={height}:d=1:speed=0.00001"]
    still = dict(style, animation="None", highlight=False)
    first = split([cue(0, 5, text)], style["words"])
    script = ""
    if first:
        sample = first[0]
        sample.update(start=0, end=5)
        if style["highlight"]:
            # Hold the second word highlighted for the whole still.
            still["highlight"] = True
            sample["words"] = [[0 if i < 2 else 5, 0 if i < 1 else 5, w[2]] for i, w in enumerate(sample["words"])]
        script = build_ass([sample], still, width, height)
    name = uuid.uuid4().hex+".ass"
    (folder/name).write_text(script or build_ass([], still, width, height), encoding="utf-8")
    draw = f"ass={name}:fontsdir=../fonts"
    if logo and Path(logo["path"]).is_file():
        media += ["-i", logo["path"]]
        filters = ["-filter_complex", f"{with_logo(shape, logo, width, height)},{draw}[out]", "-map", "[out]"]
    else:
        filters = ["-map", "0:v:0", "-vf", f"{shape},{draw}"]
    try:
        run = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", *media, *filters, "-frames:v", "1",
                              "-c:v", "mjpeg", "-q:v", "3", "-pix_fmt", "yuvj420p", "-f", "image2pipe", "-"],
                             cwd=folder, capture_output=True)
        if run.returncode or not run.stdout:
            raise RuntimeError(run.stderr.decode(errors="replace")[-500:] or "No picture at this point in the video.")
        return run.stdout
    finally:
        (folder/name).unlink(missing_ok=True)
