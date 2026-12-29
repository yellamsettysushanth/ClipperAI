import hashlib
import io
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
from PIL import Image
import engine as e
import files as f
import speech as sp
import subtitles
from edits import revise, suggest
import publish

st.set_page_config(page_title="Clipper.ai Studio",layout="wide")
e.launch()
st.title("Clipper.ai")
st.caption("Your editing studio")
root=e.ROOT
defaults_path=root/"style.json"
defaults=json.loads(defaults_path.read_text(encoding="utf-8")) if defaults_path.exists() else {}
posting_path=root/"posting.json"
posting=json.loads(posting_path.read_text(encoding="utf-8")) if posting_path.exists() else {}
looks_path=root/"looks.json"
looks=json.loads(looks_path.read_text(encoding="utf-8")) if looks_path.exists() else {}
TABS=["Import","Queue","Review edits","YouTube"]
FINISHED=("Highlights","Subtitles ready","Ready","Needs review","Uploaded","Published","Scheduled")
if "uploads" not in st.session_state:
    st.session_state.uploads=f.new_session()
page=st.session_state.get("page") or "Import"
# Open a video when it is ready, but never while another one is being edited.
if st.session_state.get("expect") and (page!="Review edits" or st.session_state.get("waiting")==st.session_state.expect):
    done=next((r for r in e.rows() if r["id"]==st.session_state.expect and r["status"] in FINISHED),None)
    if done:
        st.session_state.expect=None
        st.session_state.current=done["id"]
        st.session_state.page=page="Review edits"
working={r["id"] for r in e.rows() if r["status"] in ("Queued","Working")}
intake,queue,review,youtube=st.tabs(TABS,key="page",on_change="rerun")

def store_file(file):
    folder=root/"sources"
    folder.mkdir(exist_ok=True)
    suffix=Path(file.name).suffix.lower()
    digest=hashlib.sha256(file.getbuffer()).hexdigest()
    target=folder/(digest+suffix)
    if not target.exists():
        temp=target.with_suffix("."+uuid.uuid4().hex+".part")
        with temp.open("wb") as f:
            f.write(file.getbuffer())
        temp.replace(target)
    return target,digest


@st.cache_data(show_spinner=False,max_entries=200)
def still(style_json,layout,source,at,text,wide,font_count,logo_json="null"):
    return subtitles.preview(root,e.FF,json.loads(style_json),layout,source,at,text,wide,json.loads(logo_json))


def logo_controls(key,saved):
    """Optional brand logo. Returns its settings, or None."""
    with st.expander("Logo",expanded=bool(saved)):
        added=st.file_uploader("Logo picture (.png with a clear background looks best)",type=["png","jpg","jpeg","webp"],key="logo"+key)
        path=(saved or {}).get("path","")
        if added:
            try:
                picture=Image.open(io.BytesIO(added.getvalue())).convert("RGBA")
                picture.thumbnail((1200,1200))
                folder=root/"logos"
                folder.mkdir(exist_ok=True)
                target=folder/(hashlib.sha256(added.getvalue()).hexdigest()[:24]+".png")
                if not target.exists():
                    picture.save(target)
                path=str(target)
            except Exception:
                st.error("That picture could not be read. Try a PNG or JPG.")
        if not path or not Path(path).is_file():
            return None
        if not st.checkbox("Show the logo",True,key="logoon"+key):
            return None
        corners=["Top right","Top left","Bottom right","Bottom left"]
        now=dict(dict(corner="Top right",size=15,opacity=100),**(saved or {}))
        a,b,c=st.columns(3)
        return dict(path=path,corner=a.selectbox("Corner",corners,index=corners.index(now["corner"]),key="logocorner"+key),
                    size=b.slider("Logo size (%)",5,50,int(now["size"]),key="logosize"+key),
                    opacity=c.slider("Logo strength (%)",10,100,int(now["opacity"]),key="logoopacity"+key))


def subtitle_controls(key,saved_preset,saved,layout,source=None,moments=None,wide=False,at=0,logo=None):
    """Every subtitle choice beside a still from the real renderer. Returns preset, style."""
    presets=list(subtitles.PRESETS)
    saved_preset=saved_preset if saved_preset in presets else "Classic"
    controls,picture=st.columns([3,2])
    with controls:
        picked=st.selectbox("Start from a style",presets+["★ "+name for name in looks],index=presets.index(saved_preset),key=f"sub-{key}-preset",
                            help="Pick a look, then change anything below. Looks you save are marked with a star.")
        mine=looks.get(picked[2:]) if picked.startswith("★ ") else None
        preset=mine["preset"] if mine else picked
        now=subtitles.resolve(preset,mine["style"] if mine else saved if preset==saved_preset else None)
        # Keys include the preset, so choosing another one resets the controls to its look.
        k=lambda name:f"sub-{key}-{picked}-{name}"
        style={}
        outputs=list(subtitles.OUTPUTS)
        style["output"]=st.radio("Where should subtitles go?",outputs,index=outputs.index(now["output"]),
                                 format_func=subtitles.OUTPUTS.get,key=k("output"))
        text_tab,place_tab,color_tab,motion_tab=st.tabs(["Font","Position","Colors","Words and motion"])
        with text_tab:
            with st.expander("Add your own font"):
                extra=st.file_uploader("Font file (.ttf or .otf)",type=["ttf","otf"],key=f"sub-{key}-font-file")
                if extra and st.session_state.get(f"sub-{key}-font-added",("",))[0]!=extra.file_id:
                    try:
                        st.session_state[f"sub-{key}-font-added"]=(extra.file_id,subtitles.add_font(root,extra.name,extra.getvalue()))
                    except ValueError as err:
                        st.error(str(err))
                if extra and st.session_state.get(f"sub-{key}-font-added",("",))[0]==extra.file_id:
                    st.success(f"Added. Choose “{st.session_state[f'sub-{key}-font-added'][1]}” in the font list.")
            families=subtitles.fonts(root)
            if now["font"] not in families:
                families=[now["font"],*families]
            style["font"]=st.selectbox("Font",families,index=families.index(now["font"]),key=k("font"))
            style["size"]=st.slider("Size",*subtitles.LIMITS["size"],int(now["size"]),key=k("size"))
            style["spacing"]=st.slider("Letter spacing",*subtitles.LIMITS["spacing"],int(now["spacing"]),key=k("spacing"))
            x,y,z=st.columns(3)
            style["bold"]=x.checkbox("Bold",now["bold"],key=k("bold"))
            style["italic"]=y.checkbox("Italic",now["italic"],key=k("italic"))
            style["uppercase"]=z.checkbox("ALL CAPS",now["uppercase"],key=k("uppercase"))
        with place_tab:
            places=[*subtitles.POSITIONS,"Custom"]
            style["position"]=st.selectbox("Height on screen",places,index=places.index(now["position"]),key=k("position"),
                                           help="Choose Custom to place subtitles exactly where you want.")
            if style["position"]=="Custom":
                style["x"]=st.slider("Left ↔ right (%)",*subtitles.LIMITS["x"],int(now["x"]),key=k("x"))
                style["y"]=st.slider("Top ↕ bottom (%)",*subtitles.LIMITS["y"],int(now["y"] if now["position"]=="Custom" else subtitles.POSITIONS[now["position"]]),key=k("y"))
            else:
                sides=list(subtitles.ALIGNMENTS)
                style["align"]=st.radio("Side",sides,index=sides.index(now["align"]),horizontal=True,key=k("align"))
            if not wide:
                st.caption("YouTube Shorts shows the title and buttons over the bottom and right edge. Lower third or higher is easier to read there.")
        with color_tab:
            x,y=st.columns(2)
            style["color"]=x.color_picker("Text",now["color"],key=k("color"))
            style["outline_color"]=y.color_picker("Outline",now["outline_color"],key=k("outline_color"))
            style["outline"]=st.slider("Outline thickness",*subtitles.LIMITS["outline"],int(now["outline"]),key=k("outline"))
            style["box"]=st.checkbox("Background box",now["box"],key=k("box"))
            if style["box"]:
                style["box_color"]=st.color_picker("Box",now["box_color"],key=k("box_color"))
                style["box_opacity"]=st.slider("Box strength (%)",*subtitles.LIMITS["box_opacity"],int(now["box_opacity"]),key=k("box_opacity"))
            else:
                style["shadow"]=st.slider("Shadow",*subtitles.LIMITS["shadow"],int(now["shadow"]),key=k("shadow"))
        with motion_tab:
            style["words"]=st.slider("Words on screen at once",*subtitles.LIMITS["words"],int(now["words"]),key=k("words"),
                                     help="0 fits about two lines. Use 1–4 for fast Shorts-style subtitles.")
            style["highlight"]=st.checkbox("Highlight each word as it is spoken",now["highlight"],key=k("highlight"))
            if style["highlight"]:
                kinds=list(subtitles.HIGHLIGHTS)
                x,y=st.columns([3,1])
                style["highlight_style"]=x.selectbox("Highlight style",kinds,index=kinds.index(now["highlight_style"]),format_func=subtitles.HIGHLIGHTS.get,key=k("highlight_style"))
                style["highlight_color"]=y.color_picker("Color",now["highlight_color"],key=k("highlight_color"))
            style["animation"]=st.selectbox("Animation",subtitles.ANIMATIONS,index=subtitles.ANIMATIONS.index(now["animation"]),key=k("animation"))
        with st.popover("Save this look"):
            name=st.text_input("Name",max_chars=40,key=f"sub-{key}-look").strip()
            if st.button("Save look",key=f"sub-{key}-looksave",disabled=not name):
                looks[name]=dict(preset=preset,style=style)
                looks_path.write_text(json.dumps(looks),encoding="utf-8")
                st.success("Saved. It is now in the style list with a star.")
    with picture:
        if style["output"]=="file":
            st.info("Nothing is drawn on the video. YouTube shows these subtitles in its own style, and viewers can turn them on or off.")
        else:
            text="Your subtitles will look like this"
            if moments:
                spot=st.select_slider("Preview moment",range(len(moments)),format_func=lambda i:f"{int(moments[i][0])//60}:{moments[i][0]%60:04.1f}",
                                      key=f"sub-{key}-moment") if len(moments)>1 else 0
                _,at,text=moments[spot]
            else:
                text=st.text_input("Preview text",text,key=f"sub-{key}-sample").strip() or text
            try:
                picture_bytes=still(json.dumps(subtitles.resolve(preset,style)),layout,str(source) if source else None,at,text,wide,len(families),json.dumps(logo))
                w,h=Image.open(io.BytesIO(picture_bytes)).size
                st.image(picture_bytes,**(dict(width=280) if h>w else {}),caption="Exact preview of the finished subtitles")
            except Exception as err:
                st.warning("Preview unavailable: "+str(err))
    return preset,style


with intake:
    st.subheader("Add footage")
    if st.button("Try a sample clip"):
        demo=Path(__file__).resolve().parent/"sample"
        st.session_state.expect=e.enqueue(demo/"wheels.mp4","Wheel speed demo",dict(mode="Edit",layout="Full frame",captions=True,length=12,
            start=0,caption_style=defaults.get("caption_style","Classic"),subtitles=defaults.get("subtitles",{}),
            angle="Why the smaller wheel spins faster",credit="Clipper.ai studio sample",
            demo_cues=json.loads((demo/"captions.json").read_text(encoding="utf-8"))))
    st.iframe(f.dropzone(st.session_state.uploads),height=112)

    # Pages refresh by themselves only while they show something changing. A refresh would interrupt typing in the subtitle table.
    @st.fragment(run_every=1.5 if page=="Import" else None)
    def added_files():
        now=f.uploads(st.session_state.uploads)
        if len(now)!=st.session_state.get("upload_count",0):
            st.session_state.upload_count=len(now)
            st.rerun()
        for n,item in enumerate(now):
            x,y=st.columns([5,1])
            x.write("✓ "+item["name"])
            if y.button("Remove",key=f"drop{n}{item['digest'][:8]}"):
                f.remove(st.session_state.uploads,item["path"])
                st.rerun()
    added_files()
    files=f.uploads(st.session_state.uploads)
    mode=st.radio("What are you editing?",["Add subtitles to my finished video","Existing clips","Full recordings"],horizontal=True,
        captions=["Your edit stays the same: no trimming or cropping","Trim and shape short clips","Find highlights in long footage"])
    whole=mode=="Add subtitles to my finished video"
    with st.expander("Use a file without uploading it"):
        paths=st.text_area("File paths on this computer, one per line",placeholder="Starts instantly and uses no extra disk space.")
    made="speech"
    if whole:
        made=st.radio("How should subtitles be made?",["speech","file","type"],horizontal=True,
            format_func={"speech":"From the speech, automatically","file":"From my .srt or .vtt file","type":"I'll type them myself"}.get)
    ready=None
    if made=="file":
        given=st.file_uploader("Subtitle file",type=["srt","vtt"])
        if given:
            try:
                ready=subtitles.read_file(given.getvalue())
                st.success(f"{len(ready)} subtitles read.")
            except ValueError as err:
                st.error(str(err))
    codes=["",*sp.LANGUAGES]
    a,b,c=st.columns(3)
    language=a.selectbox("Language spoken",codes,index=codes.index(defaults["language"]) if defaults.get("language") in codes else 0,
        format_func=lambda x:sp.LANGUAGES.get(x,"Detect automatically"),disabled=made!="speech",help="Choosing the language is more accurate than detecting it.")
    quality=b.selectbox("Accuracy",list(sp.QUALITY),index=list(sp.QUALITY).index(defaults["quality"]) if defaults.get("quality") in sp.QUALITY else 0,
        format_func=lambda x:sp.QUALITY[x][0],disabled=made!="speech")
    translate=c.selectbox("Translate subtitles into",["",*sp.TARGETS],format_func=lambda x:sp.TARGETS.get(x,"Don't translate"),disabled=made=="type",
        help="Runs on this computer. The first translation downloads a 3 GB language model.")
    if made=="speech" and not language:
        st.caption("Not in English? Choose the language above. Similar languages, such as Telugu and Tamil, are easily mixed up.")
    if made=="speech" and language in sp.DENSE:
        st.caption(f"Automatic {sp.LANGUAGES[language]} subtitles need more fixing than English."+("" if quality=="best" else " Most accurate, slowest gives the best result."))
    hint=st.text_input("Names and special words (optional)",placeholder="Channel name, people, brands. Helps spell them correctly.",max_chars=300,disabled=made!="speech")
    with st.expander("More options",expanded=not whole):
        link=st.text_input("Source link or streamer credit",placeholder="YouTube video/live link, Twitch link, or creator name")
        import_link=not whole and st.checkbox("Import video from this YouTube link",value=False,help="A live broadcast downloads until it ends; then highlights are suggested.")
        overnight=import_link and st.checkbox("Overnight Shorts · automatically upload privately to YouTube Studio",
            help="After the broadcast finishes, scan the recording, render selected highlights with captions, and upload them privately.")
        angle=st.text_input("Story or working title",placeholder="What should the viewer notice?")
        a,b,c=st.columns(3)
        layouts=list(subtitles.LAYOUTS)
        layout=a.selectbox("Video shape",layouts,index=0 if whole else layouts.index(defaults["layout"]) if defaults.get("layout") in layouts else 1,key="layout"+str(whole),
            format_func=subtitles.LAYOUT_NAMES.get)
        caps=whole or b.checkbox("Generate subtitles",defaults.get("captions",True))
        length=45 if whole else c.number_input("Maximum clip length (seconds)",5,3600,45)
        straight=not whole or st.checkbox("Make the finished video straight away, without checking the words first")
        if overnight and layout=="Original shape":
            st.info("Overnight Shorts are vertical, so the whole picture will be fitted into 9:16.")
            layout="Full frame"
    caption_style,subtitle_style,logo=defaults.get("caption_style","Classic"),defaults.get("subtitles",{}),defaults.get("logo")
    with st.expander("Subtitle look"+(" (you can also change this later)" if not straight else ""),expanded=straight and caps):
        logo=logo_controls("import",logo)
        if caps:
            first=files[0]["path"] if files and Path(files[0]["path"]).is_file() else None
            wide=layout=="Original shape" and not first and st.radio("Preview shape",["Wide","Vertical"],horizontal=True)=="Wide"
            at=0
            if first:
                try:
                    at=e.duration(Path(first))*.2
                except Exception:
                    first=None
            caption_style,subtitle_style=subtitle_controls("import",caption_style,subtitle_style,layout,source=first,wide=wide,at=at,logo=logo)
    count=st.number_input("Highlights per recording",1,50,3) if mode=="Full recordings" or import_link else 1
    rank_model=st.text_input("Optional Ollama model for transcript-based highlights",placeholder="Leave blank to rank by audio changes") if mode=="Full recordings" else ""
    save,go=st.columns([1,3])
    if save.button("Remember these choices"):
        defaults_path.write_text(json.dumps(dict(layout=layout if not whole else defaults.get("layout","Full frame"),captions=caps if not whole else defaults.get("captions",True),
            caption_style=caption_style,subtitles=subtitle_style,logo=logo,language=language,quality=quality)),encoding="utf-8")
        st.success("Saved.")
    if go.button("Create subtitles" if not straight else "Make the video" if whole else "Add to queue",type="primary"):
        try:
            if overnight and not (root/"token.json").exists():
                raise ValueError("Open YouTube → Connect your channel and sign in first.")
            sources=[]
            for line in paths.splitlines():
                if not line.strip():
                    continue
                p=Path(line.strip().strip('"').strip("'")).expanduser().resolve()
                if not p.is_file():
                    raise ValueError(f"File not found: {p.name}")
                sources.append((p,p.name,f"{p}:{p.stat().st_size}:{p.stat().st_mtime_ns}"))
            for item in files:
                sources.append((Path(item["path"]),item["name"],item["digest"]))
            if import_link:
                url=e.youtube_url(link)
                if sources:
                    raise ValueError("Queue the YouTube link and local files separately.")
                sources.append((url,"YouTube · "+url.rsplit("=",1)[-1],url))
            if not sources:
                raise ValueError("Add a video first. If one is still uploading, wait for it to say Added.")
            if made=="file" and not ready:
                raise ValueError("Add your .srt or .vtt subtitle file.")
            cues_file=""
            if made!="speech":
                folder=root/"subtitles"
                folder.mkdir(exist_ok=True)
                target=folder/(uuid.uuid4().hex+".json")
                target.write_text(json.dumps(dict(start=0,length=1e9,voice="",language=language,cues=ready or [],edited=True)),encoding="utf-8")
                cues_file=str(target)
            for p,name,d in sources:
                st.session_state.expect=e.enqueue(p,name,dict(mode="Fetch" if import_link else "Discover" if mode=="Full recordings" else "Edit",
                    overnight=overnight,url=p if import_link else "",layout=layout,auto_trim=not whole,keep_quality=whole,ranking_model=rank_model,captions=caps,
                    caption_style=caption_style,subtitles=subtitle_style,logo=logo,draft=not straight,cues_file=cues_file,
                    language=language,quality=quality,translate=translate if made!="type" else "",hint=hint.strip(),length=e.duration(p) if whole else min(60,length) if overnight else length,count=count,start=0,credit=link,angle=angle,
                    auto_publish=overnight or bool(posting.get("enabled") and (root/"token.json").exists()),
                    post_visibility="private" if overnight else posting.get("visibility","private"),post_footer=posting.get("footer","")),d)
            st.session_state.uploads=f.new_session()
            st.session_state.upload_count=0
            st.session_state.started=True
            st.rerun()
        except Exception as err:
            st.error(str(err))

def watch(jobs):
    """Refresh the other pages by themselves when a job finishes."""
    done=sorted(r["id"]+r["status"] for r in jobs if r["status"] in FINISHED)
    if done!=st.session_state.get("done"):
        first="done" not in st.session_state
        st.session_state.done=done
        if not first:
            st.rerun()


@st.fragment(run_every=1.5 if page=="Import" and working else None)
def current_job():
    jobs=e.rows()
    watch(jobs)
    active=[r for r in jobs if r["status"] in ("Queued","Working")]
    mine=next((r for r in jobs if r["id"]==st.session_state.get("expect")),None)
    if mine and mine["status"]=="Failed":
        st.error(f"{mine['name']}: {mine['error']}")
    if mine and mine["status"] in ("Queued","Working"):
        st.progress(mine["pct"]/100,text=f"{mine['name']} · {mine['step']}")
    if len(active)>1:
        st.caption(f"{len(active)} videos in progress. Open Queue to see them all.")
with intake:
    current_job()


def kept_lines(options,fresh):
    return fresh or bool(json.loads(Path(options["cues_file"]).read_text(encoding="utf-8"))["cues"])


def waiting_here():
    """Progress beside the button that started it."""
    jobs=e.rows()
    watch(jobs)
    mine=next((r for r in jobs if r["id"]==st.session_state.get("waiting")),None)
    if mine and mine["status"] in ("Queued","Working"):
        st.progress(mine["pct"]/100,text=mine["step"])
    elif mine and mine["status"]=="Failed":
        st.error(mine["error"])

@st.fragment(run_every=2 if page=="Queue" and working else None)
def progress():
    jobs=e.rows()
    watch(jobs)
    if not jobs:
        st.info("Jobs appear here after you add footage.")
        return
    durations=[r["ended"]-r["started"] for r in jobs if r["ended"] and r["status"] in ("Subtitles ready","Ready","Needs review","Highlights")]
    st.caption("Speech runs on: "+sp.hardware())
    waiting=sum(r["status"] in ("Queued","Working") for r in jobs)
    st.caption(f"{waiting} unfinished · {sum(r['status']=='Ready' for r in jobs)} ready · {sum(r['status']=='Needs review' for r in jobs)} need review")
    if waiting and durations:
        avg=sum(durations)/len(durations)
        st.caption(f"Queue estimate: about {max(1,round(avg*waiting/60))} min remaining, based on completed jobs. Long recordings can take longer.")
    for r in jobs:
        with st.container(border=True):
            st.markdown("**"+r["name"]+"**")
            elapsed=max(0,(r["ended"] or time.time())-r["started"]) if r["started"] else 0
            eta="Estimating…" if not durations else f"Estimated time left: ~{max(1,round((sum(durations)/len(durations)-elapsed)/60))} min"
            st.progress(r["pct"]/100,text=f"{r['step']} · {round(elapsed)}s elapsed"+(f" · {eta}" if r["status"]=="Working" else ""))
            if r["status"]=="Queued" and st.button("Move to front",key="priority"+r["id"]):
                e.update(r["id"],priority=time.time())
            if r["error"]:
                st.error(r["error"])
            if r["status"]=="Failed" and st.button("Retry",key="retry"+r["id"]):
                e.update(r["id"],status="Queued",pct=0,error="",step="Waiting",started=None,ended=None)
                st.rerun()
with queue:
    progress()

with review:
    jobs=[r for r in e.rows() if r["status"] in FINISHED]
    if not jobs:
        st.info("Your videos appear here by themselves when they are ready.")
    else:
        ids=[r["id"] for r in jobs]
        # Stay on the same video when another one finishes.
        if st.session_state.get("current") not in ids:
            st.session_state.current=ids[0]
        labels={}
        for r in reversed(jobs):
            label=base=f"{r['name']} · {r['status']} · {datetime.fromtimestamp(r['created']):%d %b %H:%M}"
            n=1
            # The list identifies videos by their label, so every label must be different.
            while label in labels.values():
                n+=1
                label=f"{base} ({n})"
            labels[r["id"]]=label
        j=st.selectbox("Choose a video",ids,index=ids.index(st.session_state.current),key="choice"+st.session_state.current+str(len(ids)),format_func=labels.get)
        if j!=st.session_state.current:
            st.session_state.current=j
            st.rerun()
        r=next(r for r in jobs if r["id"]==j)
        opt=json.loads(r["opts"])
        res=json.loads(r["result"])
        if r["status"]=="Highlights":
            st.caption("Select a moment to render and preview. The reason explains why it was suggested.")
            if not res["picks"]:
                st.info("No clear audio peaks found. Reimport as an existing clip and set a manual trim.")
            if res["picks"] and st.button("Render all highlights and upload privately"):
                if (root/"token.json").exists():
                    e.queue_private_edits(r,res["picks"])
                    st.success("Private Shorts queued. Follow progress in Queue.")
                else:
                    st.error("Connect your channel in the YouTube tab first.")
            for idx,pick in enumerate(res["picks"]):
                t=pick["start"]
                if st.button(f"Edit from {int(t)//60}:{int(t)%60:02d} · {pick['reason']}",key=j+str(idx)):
                    e.enqueue(r["source"],r["name"],dict(opt,mode="Edit",start=t))
                    st.success("Added highlight to queue.")
            st.code(r["source"])
        else:
            draft=r["status"]=="Subtitles ready"
            original=Path(r["source"])
            capfile,webfile,textfile=(root/j/("captions"+x) for x in (".srt",".vtt",".txt"))
            stem=Path(r["name"]).stem
            separate=draft or subtitles.resolve(opt.get("caption_style","Classic"),opt.get("subtitles"))["output"]=="file"
            cuefile=root/j/"cues.json"
            data=json.loads(cuefile.read_text(encoding="utf-8")) if cuefile.exists() else None
            instruction,speech,model="",None,""
            st.markdown("#### "+("Step 2: check the words, then make your video" if draft else "Your video is ready"))
            left,right=st.columns([2,3])
            with left:
                if original.suffix.lower()[1:] in f.AUDIO and draft:
                    st.audio(f.link(j,"source"))
                elif (original if draft else root/j/"preview.mp4").is_file():
                    st.video(f.link(j,"source" if draft else "preview"),subtitles=str(webfile) if separate and webfile.exists() else None)
                    if draft and original.suffix.lower() not in (".mp4",".m4v",".mov",".webm"):
                        st.caption("Your browser may not play this type of file here. The finished MP4 will play.")
                else:
                    st.warning("The video file was moved or deleted. Add it again in Import.")
                if not draft and (root/j/"preview.mp4").is_file():
                    st.link_button("Download video",f.link(j,"download"),type="primary",width="stretch")
                    saved=Path(res.get("saved",""))
                    if res.get("saved") and saved.is_file():
                        if st.button("Show in folder",key="show"+j,width="stretch"):
                            e.show_folder(saved)
                if capfile.exists():
                    tracks=[("",capfile,webfile,textfile)]
                    if (root/j/"original.srt").exists():
                        tracks.append((" ("+sp.LANGUAGES.get(res.get("language"),"original")+")",root/j/"original.srt",root/j/"original.vtt",root/j/"original.txt"))
                    for label,*kinds in tracks:
                        for column,path,name in zip(st.columns(3),kinds,("SRT","VTT","Text")):
                            if path.exists():
                                column.download_button(name+label,path.read_bytes(),file_name=stem+label+path.suffix,mime="text/plain",key=path.name+j,width="stretch")
                    st.caption("For YouTube, download SRT. In YouTube Studio, open the video's Subtitles page, choose Upload file, then With timing.")
            with right:
                facts=[f"{int(res['duration'])//60}:{int(res['duration'])%60:02d} long"]
                if res.get("language") in sp.LANGUAGES:
                    facts.append(sp.LANGUAGES[res["language"]]+" speech")
                if res.get("translated") in sp.LANGUAGES:
                    facts.append("translated into "+sp.LANGUAGES[res["translated"]])
                if r["started"] and r["ended"]:
                    facts.append(f"done in {max(1,round(r['ended']-r['started']))} seconds")
                st.caption(" · ".join(facts))
                for n in res["notes"]:
                    st.warning(n)
                caps_on=st.checkbox("Show subtitles",bool(opt.get("captions")),key="capson"+j)
                lines,table,before=[],[],[]
                if caps_on and data:
                    lines=subtitles.split([subtitles.cue(**c) for c in data["cues"]])
                    for c in lines:
                        c.update(start=round(c["start"],2),end=round(c["end"],2))
                    before=[dict(start=c["start"],end=c["end"],text=c["text"],check=", ".join(dict.fromkeys(w for _,w in c["doubt"]))) for c in lines]
                    if not before:
                        typed=st.text_area("Type or paste your subtitles, one per line",height=170,key="typed"+j)
                        if st.button("Place them on the video",key="place"+j,type="primary"):
                            if typed.strip():
                                data["cues"]=subtitles.spread(typed.splitlines(),res["duration"])
                                data["edited"]=True
                                cuefile.write_text(json.dumps(data),encoding="utf-8")
                                subtitles.write_tracks([subtitles.cue(**c) for c in data["cues"]],root/j)
                                st.rerun()
                            else:
                                st.error("Type at least one line first.")
                        st.caption("They are spread evenly across the video. You can then set exact times in the table.")
                    unsure=sum(bool(row["check"]) for row in before)
                    if unsure:
                        st.caption(f"{unsure} of {len(before)} lines have words the app was unsure about. They are listed under Check.")
                    if before:
                        st.caption("Click any line to change it. Use the empty row at the bottom to add one, or tick rows to delete them.")
                        table=st.data_editor(before,num_rows="dynamic",key="words"+j+str(len(before)),height=360,column_order=["start","end","text","check"],column_config={
                            "start":st.column_config.NumberColumn("Start",min_value=0.0,step=.01,format="%.2f",width="small"),
                            "end":st.column_config.NumberColumn("End",min_value=0.0,step=.01,format="%.2f",width="small"),
                            "text":st.column_config.TextColumn("Subtitle",width="large"),
                            "check":st.column_config.TextColumn("Check",width="small",disabled=True,help="Words the app was unsure about")})
                    a,b=st.columns(2)
                    find=a.text_input("Find",key="find"+j)
                    swap=b.text_input("Replace with",key="swap"+j,help="Changes every place this word appears when you make the video.")
            layouts=list(subtitles.LAYOUTS)
            with st.expander("Language, accuracy and translation"):
                x,y,z=st.columns(3)
                codes=["",*sp.LANGUAGES]
                new_language=x.selectbox("Language spoken",codes,index=codes.index(opt.get("language","")) if opt.get("language","") in codes else 0,
                    format_func=lambda c:sp.LANGUAGES.get(c,"Detect automatically"),key="lang"+j)
                new_quality=y.selectbox("Accuracy",list(sp.QUALITY),index=list(sp.QUALITY).index(opt.get("quality","accurate")),format_func=lambda c:sp.QUALITY[c][0],key="quality"+j)
                targets=["",*sp.TARGETS]
                new_translate=z.selectbox("Translate into",targets,index=targets.index(opt.get("translate","")) if opt.get("translate","") in targets else 0,
                    format_func=lambda c:sp.TARGETS.get(c,"Don't translate"),key="translate"+j)
                new_hint=st.text_input("Names and special words",opt.get("hint",""),max_chars=300,key="hint"+j)
                relisten=(new_language,new_quality,new_hint.strip())!=(opt.get("language",""),opt.get("quality","accurate"),opt.get("hint",""))
                if relisten:
                    st.caption("This listens to the video again, so wording you corrected will be replaced.")
                again=st.button("Update subtitles",key="again"+j,disabled=not relisten and new_translate==opt.get("translate",""))
            if caps_on:
                st.subheader("Look")
            x,y=st.columns(2)
            new_layout=x.selectbox("Video shape",layouts,index=layouts.index(opt["layout"]) if opt.get("layout") in layouts else 0,format_func=subtitles.LAYOUT_NAMES.get,key="shape"+j)
            with y:
                new_logo=logo_controls("review"+j,opt.get("logo"))
            style_name,style=opt.get("caption_style","Classic"),opt.get("subtitles",{})
            if caps_on:
                moments=[(c["start"],res["start"]+(c["start"]+c["end"])/2,c["text"]) for c in lines] if original.is_file() else []
                style_name,style=subtitle_controls("review"+j,style_name,style,new_layout,original if original.is_file() else None,moments,logo=new_logo,
                    at=res["start"]+res["duration"]*.2)
            with st.expander("More editing tools"):
                st.write(res.get("reason",""))
                instruction=st.text_input("Change the cut",placeholder="Start 3 seconds earlier",key="edit"+j)
                speech=st.audio_input("Optional voiceover",key="speech"+j)
                model=st.text_input("Optional local Ollama model",placeholder="Installed model name",key="model"+j)
                if st.button("Suggest commentary",key="script"+j):
                    try:
                        if not model:
                            raise ValueError("Select a local Ollama model for a generated script, or record your own take.")
                        script=suggest("Write one brief commentary suggestion based only on this transcript. Do not invent visual events. If context is insufficient ask for the editor's observation. JSON key: script. Transcript: "+(capfile.read_text(encoding="utf-8")[:12000] if capfile.exists() else "")+" Editor's angle: "+opt.get("angle",""),model)
                        st.session_state["draftscript"+j]=str(script["script"])
                    except Exception as err:
                        st.error(str(err))
                if st.session_state.get("draftscript"+j):
                    st.write(st.session_state["draftscript"+j])
            make=st.button("Make the video" if draft else "Make the video again with these changes",key="render"+j,type="primary",width="stretch")
            if make or again:
                try:
                    # Wording already includes earlier replacements and sample captions.
                    base={key:value for key,value in opt.items() if not data or key not in ("replace_from","replace_to","demo_cues","cues_file")}
                    changed=revise(base,instruction,e.duration(original),model) if instruction.strip() else dict(base)
                    if speech:
                        changed["voice"]=str(store_file(speech)[0])
                    changed["captions"]=caps_on if caps_on!=bool(opt.get("captions")) else changed.get("captions",caps_on)
                    plain=lambda rows:[(row.get("start"),row.get("end"),row.get("text")) for row in rows]
                    edited=bool(caps_on and data and plain(table)!=plain(before))
                    swapped=bool(caps_on and data and find)
                    if new_layout!=opt.get("layout"):
                        changed["layout"]=new_layout
                    changed.update(caption_style=style_name,subtitles=style,logo=new_logo,draft=bool(again),checked=not again)
                    if again:
                        changed.update(language=new_language,quality=new_quality,hint=new_hint.strip(),translate=new_translate)
                    if data and not (again and relisten):
                        kept=dict(data,edited=edited or swapped or data.get("edited",False))
                        if edited:
                            kept["cues"]=subtitles.apply_edits(lines,table)
                        if swapped:
                            kept["cues"]=[c for c in (subtitles.retext(subtitles.cue(**c),c["text"].replace(find,swap)) for c in kept["cues"]) if c["text"]]
                        folder=root/"subtitles"
                        folder.mkdir(exist_ok=True)
                        target=folder/(uuid.uuid4().hex+".json")
                        target.write_text(json.dumps(kept),encoding="utf-8")
                        changed["cues_file"]=str(target)
                    if caps_on and data and not kept_lines(changed,again and relisten):
                        raise ValueError("Add at least one subtitle line, or untick Show subtitles.")
                    st.session_state.expect=st.session_state.waiting=e.enqueue(r["source"],r["name"],changed)
                except Exception as err:
                    st.error(str(err))
            waiting=st.session_state.get("waiting")
            active=any(r["id"]==waiting and r["status"] in ("Queued","Working") for r in e.rows())
            st.fragment(waiting_here,run_every=1.5 if active and page=="Review edits" else None)()

with youtube:
    st.subheader("Approve uploads")
    with st.expander("Connect your channel",expanded=not (root/"token.json").exists()):
        st.write("Enable YouTube Data API v3 in Google Cloud. Create an OAuth desktop client and add your Google account as a test user if the app is in testing. Select its downloaded JSON below.")
        client=st.file_uploader("Desktop OAuth client JSON",type=["json"])
        if st.button("Sign in with Google"):
            try:
                if client:
                    data=json.loads(client.getvalue())
                    if "installed" not in data:
                        raise ValueError("Choose a Desktop app client JSON.")
                    (root/"client.json").write_text(json.dumps(data),encoding="utf-8")
                    (root/"client.json").chmod(0o600)
                    (root/"token.json").unlink(missing_ok=True)
                st.session_state.api=publish.service()
                st.session_state.channel=publish.channel(st.session_state.api)
                st.success("Connected.")
            except Exception as err:
                st.error(str(err))
    if "channel" in st.session_state:
        st.write("Posting to **"+st.session_state.channel[0]+"**")
        st.subheader("Automatic posting for future drafts")
        auto=st.checkbox("Automatically upload ready drafts",value=posting.get("enabled",False),help="Only new jobs you queue after saving are uploaded. Drafts needing review stay in the studio.")
        auto_visibility=st.selectbox("Automatic visibility",["private","unlisted","public"],index=["private","unlisted","public"].index(posting.get("visibility","private")) if posting.get("visibility") in ("private","unlisted","public") else 0)
        footer=st.text_area("Description footer",value=posting.get("footer",""),help="Source credit from Import is added above this footer.")
        if st.button("Save automatic posting settings"):
            posting_path.write_text(json.dumps({"enabled":auto,"visibility":auto_visibility,"footer":footer}),encoding="utf-8")
            posting_path.chmod(0o600)
            st.success("Saved for future jobs. Review a private upload before selecting public.")
        choices=[r for r in e.rows() if r["status"] in ("Ready","Needs review","Uploaded","Published","Scheduled")]
        selected=st.multiselect("Select reviewed drafts",choices,format_func=lambda x:x["name"]+" · "+x["id"][:6])
        first=not any(r["video_id"] for r in e.rows())
        visibility=st.selectbox("Visibility",["private"] if first else ["private","unlisted","public","schedule"])
        when=None
        if visibility=="schedule":
            day=st.date_input("Date (UTC)")
            at=st.time_input("Time (UTC)")
            when=datetime.combine(day,at,tzinfo=timezone.utc)
        posts=[]
        for r in selected:
            result=json.loads(r["result"])
            st.caption(r["name"])
            title=st.text_input("Title",result["title"],max_chars=100,key="title"+r["id"])
            description=st.text_area("Description and credit",result["description"],key="desc"+r["id"])
            posts.append((r,title,description))
        if st.button("Approve and upload",disabled=not posts,type="primary"):
            if when and when<=datetime.now(timezone.utc):
                st.error("Choose a future UTC time.")
            else:
                for r,title,description in posts:
                    try:
                        vid=publish.post(st.session_state.api,r,title,description,visibility,when.isoformat() if when else None)
                        st.success("Saved to YouTube: https://youtu.be/"+vid)
                    except Exception as err:
                        st.error(r["name"]+": "+str(err))
