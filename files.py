"""A small local file service: uploads go straight to disk and videos stream from disk, so size is not limited by memory."""
import hashlib
import json
import mimetypes
import re
import secrets
import shutil
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import engine

VIDEO = ("mp4", "mov", "mkv", "ts", "webm", "m4v", "avi", "mpg", "mpeg", "mts", "m2ts", "wmv", "flv", "3gp")
AUDIO = ("mp3", "wav", "m4a", "aac", "flac", "ogg", "opus", "wma")
TOKEN = secrets.token_urlsafe(24)
PAGES = ("http://127.0.0.1:8642", "http://localhost:8642")
BLOCK = 4*1024*1024
_uploads = {}
_lock = threading.Lock()
_server = None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def allow(self):
        origin = self.headers.get("Origin", "")
        # Only the studio page on this computer may read the answers.
        self.send_header("Access-Control-Allow-Origin", origin if origin in PAGES else PAGES[0])
        self.send_header("Vary", "Origin")

    def reply(self, status, message=""):
        body = json.dumps(dict(message=message)).encode()
        self.send_response(status)
        self.allow()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status >= 400:
            # The rest of a refused upload is not read, so this connection cannot be reused.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def parts(self):
        pieces = [unquote(p) for p in urlparse(self.path).path.strip("/").split("/")]
        return pieces[1:] if secrets.compare_digest(pieces[0].encode(), TOKEN.encode()) else []

    def do_OPTIONS(self):
        self.send_response(204)
        self.allow()
        self.send_header("Access-Control-Allow-Methods", "PUT, GET, HEAD")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PUT(self):
        parts = self.parts()
        name = Path((parse_qs(urlparse(self.path).query).get("name") or [""])[0].replace("\\", "/")).name
        suffix = Path(name).suffix.lower()
        if len(parts) != 2 or parts[0] != "upload" or parts[1] not in _uploads:
            return self.reply(403, "Refresh the page and add the file again.")
        if suffix[1:] not in VIDEO+AUDIO:
            return self.reply(415, "This file type is not supported.")
        try:
            size = int(self.headers["Content-Length"])
        except (KeyError, TypeError, ValueError):
            return self.reply(411, "The file size is missing.")
        if size <= 0:
            return self.reply(400, "This file is empty.")
        folder = engine.ROOT/"sources"
        folder.mkdir(exist_ok=True)
        if shutil.disk_usage(folder).free < size+500*1024*1024:
            return self.reply(507, "There is not enough free disk space for this file.")
        temp = folder/(uuid.uuid4().hex+".part")
        digest, left = hashlib.sha256(), size
        try:
            with temp.open("wb") as out:
                while left:
                    block = self.rfile.read(min(BLOCK, left))
                    if not block:
                        raise ConnectionError
                    out.write(block)
                    digest.update(block)
                    left -= len(block)
            target = folder/(digest.hexdigest()+suffix)
            if target.exists():
                temp.unlink()
            else:
                temp.replace(target)
        except ConnectionError:
            self.close_connection = True
            return
        except OSError as error:
            return self.reply(500, "The file could not be saved: "+str(error))
        finally:
            temp.unlink(missing_ok=True)
        with _lock:
            if parts[1] in _uploads:
                _uploads[parts[1]].append(dict(name=name, path=str(target), digest=digest.hexdigest(), size=size))
        self.reply(200, "Added")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parts = self.parts()
        job = next((r for r in engine.rows() if r["id"] == parts[1]), None) if len(parts) == 3 and parts[0] == "media" else None
        if not job:
            return self.reply(404, "Not found")
        finished = parts[2] != "source"
        path = engine.ROOT/job["id"]/"preview.mp4" if finished else Path(job["source"])
        if not path.is_file():
            return self.reply(404, "The file was moved or deleted.")
        size = path.stat().st_size
        start, end, status = 0, size-1, 200
        wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if wanted and (wanted[1] or wanted[2]):
            if wanted[1]:
                start, end = int(wanted[1]), min(size-1, int(wanted[2] or size-1))
            else:
                start = max(0, size-int(wanted[2]))
            if start > end:
                self.send_response(416)
                self.allow()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.allow()
        self.send_header("Content-Type", "video/mp4" if finished else mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end-start+1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if parts[2] == "download":
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(engine.finished_name(job)+".mp4"))
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as file:
                file.seek(start)
                left = end-start+1
                while left:
                    block = file.read(min(BLOCK, left))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)
        except OSError:
            # The browser stops reading whenever someone skips through a video.
            self.close_connection = True


def start():
    global _server
    with _lock:
        if _server is None:
            _server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            _server.daemon_threads = True
            threading.Thread(target=_server.serve_forever, daemon=True).start()
            # Clear pieces of uploads that were interrupted when the app closed.
            for piece in (engine.ROOT/"sources").glob("*.part"):
                piece.unlink(missing_ok=True)
    return f"http://127.0.0.1:{_server.server_address[1]}/{TOKEN}"


def link(job_id, kind):
    return f"{start()}/media/{job_id}/{kind}"


def new_session():
    session = secrets.token_urlsafe(12)
    with _lock:
        _uploads[session] = []
    return session


def uploads(session):
    with _lock:
        return list(_uploads.get(session, []))


def remove(session, path):
    with _lock:
        _uploads[session] = [u for u in _uploads.get(session, []) if u["path"] != path]


def dropzone(session):
    """The drag-and-drop box. The browser sends each file from disk without loading it into memory."""
    return """<!doctype html><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,sans-serif;color:#f0f3f5;background:transparent}
#zone{display:block;position:relative;overflow:hidden;width:100%;height:112px;border:2px dashed #5b6b78;border-radius:12px;padding:10px 16px;text-align:center;background:#1d252d;cursor:pointer;color:inherit;font:inherit}
#zone:hover,#zone:focus-visible,#zone.over{border-color:#86dfa9;outline:none}
b{display:block;font-size:17px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#note{display:block;color:#a9b4bd;margin-top:4px}
#bad{display:block;color:#ff9d9d;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#fill{position:absolute;left:0;bottom:0;height:6px;width:0;background:#86dfa9}</style>
<button id="zone" type="button"><b id="title"></b><span id="note" aria-live="polite"></span><span id="bad" role="alert"></span><span id="fill"></span></button>
<input id="pick" type="file" multiple hidden accept="ACCEPT"><script>
const get=id=>document.getElementById(id),zone=get("zone"),pick=get("pick"),wait=[];let busy=false,wrong=[];
function show(title,note,done){get("title").textContent=title;get("note").textContent=note;get("fill").style.width=done+"%";get("bad").textContent=get("bad").title=wrong.join("   ")}
const idle=()=>show("Drop your video here, or click to choose","Any size. Video or audio files.",0);idle();
zone.onclick=()=>pick.click();pick.onchange=()=>{add(pick.files);pick.value=""};
for(const t of ["dragenter","dragover"])document.addEventListener(t,e=>{e.preventDefault();zone.classList.add("over")});
for(const t of ["dragleave","drop"])document.addEventListener(t,e=>{e.preventDefault();zone.classList.remove("over")});
document.addEventListener("drop",e=>add(e.dataTransfer.files));
function add(files){if(!busy)wrong=[];wait.push(...files);next()}
function next(){if(busy)return;if(!wait.length)return idle();busy=true;const file=wait.shift(),more=wait.length?` · ${wait.length} more waiting`:"",x=new XMLHttpRequest();
const done=problem=>{if(problem)wrong.push(file.name+": "+problem);busy=false;next()};
show("Adding "+file.name,"0%"+more,0);x.open("PUT","ADDRESS/upload/SESSION?name="+encodeURIComponent(file.name));
x.upload.onprogress=e=>{const p=Math.floor(e.loaded/e.total*100);show("Adding "+file.name,(p<100?p+"%":"Almost done")+more,p)};
x.onload=()=>{let m="";try{m=JSON.parse(x.responseText).message}catch(_){}done(x.status===200?"":m||"could not be added")};
x.onerror=()=>done("could not be added. Is the Clipper.ai window still open?");x.send(file)}
</script>""".replace("ACCEPT", ",".join("."+s for s in VIDEO+AUDIO)).replace("ADDRESS", start()).replace("SESSION", session)
