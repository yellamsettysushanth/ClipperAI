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
intake,queue,review,youtube=st.tabs(["Import","Queue","Review edits","YouTube"])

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
def still(style_json,layout,source,at,text,wide,font_count):
    return subtitles.preview(root,e.FF,json.loads(style_json),layout,source,at,text,wide)


def subtitle_controls(key,saved_preset,saved,layout,source=None,moments=None,wide=False):
    """Every subtitle choice beside a still from the real renderer. Returns preset, style."""
    presets=list(subtitles.PRESETS)
    saved_preset=saved_preset if saved_preset in presets else "Classic"
    controls,picture=st.columns([3,2])
    with controls:
        preset=st.selectbox("Start from a style",presets,index=presets.index(saved_preset),key=f"sub-{key}-preset",
                            help="Pick a look, then change anything below.")
        now=subtitles.resolve(preset,saved if preset==saved_preset else None)
        # Keys include the preset, so choosing another one resets the controls to its look.
        k=lambda name:f"sub-{key}-{preset}-{name}"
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
                style["highlight_color"]=st.color_picker("Highlight",now["highlight_color"],key=k("highlight_color"))
            style["animation"]=st.selectbox("Animation",subtitles.ANIMATIONS,index=subtitles.ANIMATIONS.index(now["animation"]),key=k("animation"))
    with picture:
        if style["output"]=="file":
            st.info("Nothing is drawn on the video. YouTube shows these subtitles in its own style, and viewers can turn them on or off.")
        else:
            at,text=0,"Your subtitles will look like this"
            if moments:
                spot=st.select_slider("Preview moment",range(len(moments)),format_func=lambda i:f"{int(moments[i][0])//60}:{int(moments[i][0])%60:02d}",
                                      key=f"sub-{key}-moment") if len(moments)>1 else 0
                _,at,text=moments[spot]
            else:
                text=st.text_input("Preview text",text,key=f"sub-{key}-sample").strip() or text
            try:
                picture_bytes=still(json.dumps(subtitles.resolve(preset,style)),layout,str(source) if source else None,at,text,wide,len(families))
                w,h=Image.open(io.BytesIO(picture_bytes)).size
                st.image(picture_bytes,**(dict(width=280) if h>w else {}),caption="Exact preview of the finished subtitles")
            except Exception as err:
                st.warning("Preview unavailable: "+str(err))
    return preset,style


with intake:
    st.subheader("Add footage")
    if st.button("Try a sample clip"):
        demo=Path(__file__).resolve().parent/"sample"
        e.enqueue(demo/"wheels.mp4","Wheel speed demo",dict(mode="Edit",layout="Full frame",captions=True,length=12,
            start=0,caption_style=defaults.get("caption_style","Classic"),subtitles=defaults.get("subtitles",{}),
            angle="Why the smaller wheel spins faster",credit="Clipper.ai studio sample",
            demo_cues=json.loads((demo/"captions.json").read_text(encoding="utf-8"))))
        st.success("Sample queued with provided English captions. Open Queue to follow it.")
    mode=st.radio("What are you editing?",["Add subtitles to my finished video","Existing clips","Full recordings"],horizontal=True,
        captions=["Your edit stays the same: no trimming or cropping","Trim and shape short clips","Find highlights in long footage"])
    whole=mode=="Add subtitles to my finished video"
    files=st.file_uploader("Drop videos here",type=["mp4","mov","mkv","ts","webm","m4v"],accept_multiple_files=True)
    paths=st.text_area("Or paste local file paths, one per line",placeholder="Use a local path for large recordings.")
    link=st.text_input("Source link or streamer credit",placeholder="YouTube video/live link, Twitch link, or creator name")
    import_link=not whole and st.checkbox("Import video from this YouTube link",value=False,help="A live broadcast downloads until it ends; then highlights are suggested.")
    overnight = import_link and st.checkbox("Overnight Shorts · automatically upload privately to YouTube Studio",
        help="After the broadcast finishes, scan the recording, render selected highlights with captions, and upload them privately.")
    if link and not files and not paths.strip() and not import_link:
        st.info("Attach the original recording or enter its local path." if whole else "Attach the original recording, enter its local path, or choose YouTube link import.")
    angle=st.text_input("Story or working title",placeholder="What should the viewer notice?")
    a,b,c=st.columns(3)
    layouts=["Full frame","Center crop","Original shape"]
    layout=a.selectbox("Video shape",layouts,index=2 if whole else layouts.index(defaults["layout"]) if defaults.get("layout") in layouts else 0,key="layout"+str(whole),
        help="Full frame and Center crop make a vertical Short. Original shape keeps the video as you made it.")
    caps=whole or b.checkbox("Generate subtitles",defaults.get("captions",True))
    length=45 if whole else c.number_input("Maximum clip length (seconds)",5,3600,45)
    if overnight and layout=="Original shape":
        st.info("Overnight Shorts are vertical, so Full frame will be used.")
        layout="Full frame"
    caption_style,subtitle_style=defaults.get("caption_style","Classic"),defaults.get("subtitles",{})
    if caps:
        with st.container(border=True):
            st.subheader("Subtitles")
            wide=layout=="Original shape" and st.radio("Preview shape",["Wide","Vertical"],horizontal=True)=="Wide"
            caption_style,subtitle_style=subtitle_controls("import",caption_style,subtitle_style,layout,wide=wide)
    count=st.number_input("Highlights per recording",1,50,3) if mode=="Full recordings" or import_link else 1
    rank_model=st.text_input("Optional Ollama model for transcript-based highlights",placeholder="Leave blank to rank by audio changes") if mode=="Full recordings" else ""
    if st.button("Remember style"):
        defaults_path.write_text(json.dumps(dict(layout=layout,captions=caps,caption_style=caption_style,subtitles=subtitle_style)),encoding="utf-8")
        st.success("Style saved.")
    if st.button("Add to queue",type="primary"):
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
            for f in files:
                p,d=store_file(f)
                sources.append((p,f.name,d))
            if import_link:
                url=e.youtube_url(link)
                if sources:
                    raise ValueError("Queue the YouTube link and local files separately.")
                sources.append((url,"YouTube · "+url.rsplit("=",1)[-1],url))
            if not sources:
                raise ValueError("Add a recording first.")
            for p,name,d in sources:
                e.enqueue(p,name,dict(mode="Fetch" if import_link else "Discover" if mode=="Full recordings" else "Edit",
                    overnight=overnight,url=p if import_link else "",layout=layout,auto_trim=not whole,keep_quality=whole,ranking_model=rank_model,captions=caps,
                    caption_style=caption_style,subtitles=subtitle_style,length=e.duration(p) if whole else min(60,length) if overnight else length,count=count,start=0,credit=link,angle=angle,
                    auto_publish=overnight or bool(posting.get("enabled") and (root/"token.json").exists()),
                    post_visibility="private" if overnight else posting.get("visibility","private"),post_footer=posting.get("footer","")),d)
            st.success(f"Added {len(sources)} to the queue. Open Queue for progress.")
        except Exception as err:
            st.error(str(err))

@st.fragment(run_every=3)
def progress():
    jobs=e.rows()
    if not jobs:
        st.info("Jobs appear here after you add footage.")
        return
    durations=[r["ended"]-r["started"] for r in jobs if r["ended"] and r["status"] in ("Ready","Needs review","Highlights")]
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
    if st.button("Refresh drafts"):
        st.rerun()
    jobs=[r for r in e.rows() if r["status"] in ("Highlights","Ready","Needs review","Uploaded","Published","Scheduled")]
    if not jobs:
        st.info("When a job finishes, click Refresh drafts.")
    else:
        r=st.selectbox("Choose a draft",jobs,format_func=lambda x:f"{x['name']} · {x['status']} · {x['id'][:6]}")
        j=r["id"]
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
            left,right=st.columns([1,2])
            video=root/j/"preview.mp4"
            capfile=root/j/"captions.srt"
            webfile=root/j/"captions.vtt"
            stem=Path(r["name"]).stem
            separate=subtitles.resolve(opt.get("caption_style","Classic"),opt.get("subtitles"))["output"]=="file"
            left.video(str(video),subtitles=str(webfile) if separate and webfile.exists() else None)
            with video.open("rb") as f:
                left.download_button("Download MP4",f,file_name=stem+("-short.mp4" if res.get("short",True) else "-subtitled.mp4"),mime="video/mp4")
            if capfile.exists():
                left.download_button("Download YouTube subtitles (.srt)",capfile.read_bytes(),file_name=stem+".srt",mime="application/x-subrip",key="srt"+j)
                if webfile.exists():
                    left.download_button("Download web subtitles (.vtt)",webfile.read_bytes(),file_name=stem+".vtt",mime="text/vtt",key="vtt"+j)
                left.caption("In YouTube Studio, open the video's Subtitles page, choose Upload file, then With timing.")
            with right:
                st.write(f"Source starts at {res['start']:.1f}s · {res['duration']:.1f}s · {opt['layout']}")
                st.caption(res.get("reason",""))
                for n in res["notes"]:
                    st.warning(n)
                cuefile=root/j/"cues.json"
                data=json.loads(cuefile.read_text(encoding="utf-8")) if cuefile.exists() else None
                if capfile.exists() and not data:
                    with st.expander("Read captions"):
                        st.text(capfile.read_text(encoding="utf-8"))
                model=st.text_input("Optional local Ollama model",placeholder="Installed model name",key="model"+j)
                if st.button("Suggest commentary",key="script"+j):
                    try:
                        if not model:
                            raise ValueError("Select a local Ollama model for a generated script, or record your own take below.")
                        script=suggest("Write one brief commentary suggestion based only on this transcript. Do not invent visual events. If context is insufficient ask for the editor's observation. JSON key: script. Transcript: "+(capfile.read_text(encoding="utf-8")[:12000] if capfile.exists() else "")+" Editor's angle: "+opt["angle"],model)
                        st.session_state["draftscript"+j]=str(script["script"])
                    except Exception as err:
                        st.error(str(err))
                if st.session_state.get("draftscript"+j):
                    st.write(st.session_state["draftscript"+j])
                instruction=st.text_input("Change the edit",placeholder="Start 3 seconds earlier",key="edit"+j)
                speech=st.audio_input("Optional voiceover",key="speech"+j)
            st.subheader("Subtitles")
            caps_on=st.checkbox("Show subtitles in this draft",bool(opt.get("captions")),key="capson"+j)
            style_name,style,lines,table=opt.get("caption_style","Classic"),opt.get("subtitles",{}),[],[]
            if caps_on:
                if data:
                    lines=subtitles.split([subtitles.cue(**c) for c in data["cues"]])
                    for c in lines:
                        c.update(start=round(c["start"],2),end=round(c["end"],2))
                    before=[dict(start=c["start"],end=c["end"],text=c["text"]) for c in lines]
                    with st.expander("Fix the words or timing",expanded=False):
                        st.caption("Click a cell to change it. Add a row at the bottom, or select rows to delete them. Times are seconds from the start of this draft.")
                        table=st.data_editor(before,num_rows="dynamic",key="words"+j,column_config={
                            "start":st.column_config.NumberColumn("Start",min_value=0.0,step=.01,format="%.2f",width="small"),
                            "end":st.column_config.NumberColumn("End",min_value=0.0,step=.01,format="%.2f",width="small"),
                            "text":st.column_config.TextColumn("Subtitle",width="large")})
                original=Path(r["source"])
                moments=[(c["start"],res["start"]+(c["start"]+c["end"])/2,c["text"]) for c in lines] if original.is_file() else []
                style_name,style=subtitle_controls("review"+j,opt.get("caption_style","Classic"),opt.get("subtitles",{}),opt["layout"],
                    original if moments else None,moments,wide=False)
            if st.button("Render revised draft",key="render"+j,type="primary"):
                try:
                    # Wording already includes earlier replacements and sample captions.
                    base={key:value for key,value in opt.items() if not data or key not in ("replace_from","replace_to","demo_cues","cues_file")}
                    changed=revise(base,instruction,e.duration(Path(r["source"])),model) if instruction.strip() else dict(base)
                    if speech:
                        changed["voice"]=str(store_file(speech)[0])
                    changed["captions"]=caps_on if caps_on!=bool(opt.get("captions")) else changed.get("captions",caps_on)
                    edited=bool(caps_on and data and table!=before)
                    same_style=subtitles.resolve(style_name,style)==subtitles.resolve(opt.get("caption_style","Classic"),opt.get("subtitles"))
                    if not instruction.strip() and not speech and not edited and same_style and caps_on==bool(opt.get("captions")):
                        raise ValueError("Change the subtitles, add an edit instruction, or record a voiceover.")
                    changed.update(caption_style=style_name,subtitles=style)
                    if data:
                        kept=dict(data,edited=edited or data.get("edited",False))
                        if edited:
                            kept["cues"]=subtitles.apply_edits(lines,table)
                        folder=root/"subtitles"
                        folder.mkdir(exist_ok=True)
                        target=folder/(uuid.uuid4().hex+".json")
                        target.write_text(json.dumps(kept),encoding="utf-8")
                        changed["cues_file"]=str(target)
                    e.enqueue(r["source"],r["name"],changed)
                    st.success("Revision queued. Your previous preview is saved.")
                except Exception as err:
                    st.error(str(err))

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
