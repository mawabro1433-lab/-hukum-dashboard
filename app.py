import os, json, uuid, asyncio, threading, secrets, time, subprocess, shlex
from pathlib import Path
from functools import wraps
from concurrent.futures import TimeoutError as FutureTimeout
from urllib.parse import urlparse
import discord, yt_dlp
from cryptography.fernet import Fernet
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

BASE=Path(__file__).resolve().parent
DATA=BASE/"instance"; UP=BASE/"uploads"
DATA.mkdir(exist_ok=True); UP.mkdir(exist_ok=True)
load_dotenv(BASE/".env")
app=Flask(__name__); app.secret_key=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",MAX_CONTENT_LENGTH=40*1024*1024)
KEY=DATA/"token.key"
if not KEY.exists(): KEY.write_bytes(Fernet.generate_key())
fernet=Fernet(KEY.read_bytes())
ACCOUNTS=DATA/"accounts.json"; BOTS=DATA/"bots.json"
def read(path,default):
    try: return json.loads(path.read_text())
    except Exception: return default
def write(path,obj):
    tmp=path.with_suffix(".tmp"); tmp.write_text(json.dumps(obj,indent=2)); tmp.replace(path)
    try: path.chmod(0o600)
    except: pass
def accounts(): return read(ACCOUNTS,[])
def bots(): return read(BOTS,[])
def save_accounts(x): write(ACCOUNTS,x)
def save_bots(x): write(BOTS,x)
def init_admin():
    # Owner credentials are configured in Render Environment Variables.
    # The defaults below are used only if those variables are not set.
    username=os.getenv("ADMIN_USERNAME", "HUKUM").strip()
    password=os.getenv("ADMIN_PASSWORD", "HUKUM1433")
    a=accounts()
    owner=next((x for x in a if x.get("id")=="owner"), None)
    if owner is None:
        owner={"id":"owner","role":"ADMIN","status":"active","bot_limit":100,"announcement":True,"parent":None}
        a.append(owner)
    owner["username"]=username
    owner["password"]=generate_password_hash(password)
    owner["role"]="ADMIN"
    owner["status"]="active"
    owner["bot_limit"]=100
    owner["announcement"]=True
    save_accounts(a)
init_admin()
def csrf():
    if "csrf" not in session: session["csrf"]=secrets.token_urlsafe(24)
    return session["csrf"]
app.jinja_env.globals["csrf_token"]=csrf
def current(): return next((a for a in accounts() if a["id"]==session.get("aid")),None)
def auth(fn):
    @wraps(fn)
    def w(*args,**kwargs):
        a=current()
        if not a or a.get("status")!="active": session.clear(); return redirect(url_for("login"))
        return fn(*args,**kwargs)
    return w
def api(fn):
    @wraps(fn)
    @auth
    def w(*args,**kwargs):
        if request.headers.get("X-CSRF-Token")!=session.get("csrf"): return jsonify(error="Security check failed"),403
        return fn(*args,**kwargs)
    return w
def owned_bots(a):
    allowed={a["id"]}
    if a["role"]=="ADMIN": allowed={x["id"] for x in accounts()}
    if a["role"]=="RESELLER": allowed|={x["id"] for x in accounts() if x.get("parent")==a["id"]}
    return [b for b in bots() if b.get("owner") in allowed]
def limit_for(a): return min(100,int(a.get("bot_limit",0))) if a["role"]=="ADMIN" else max(0,int(a.get("bot_limit",0)))

class Bot:
    def __init__(self,ident,name,token):
        self.id,self.name,self.token=ident,name,token; self.status="connecting"; self.error=None
        intents=discord.Intents.none(); intents.guilds=True; intents.voice_states=True; intents.messages=True
        self.client=discord.Client(intents=intents); self.task=None
        @self.client.event
        async def on_ready(): self.status="online"; self.error=None
        @self.client.event
        async def on_disconnect(): self.status="offline"
    async def run(self):
        try: await self.client.start(self.token)
        except Exception as e: self.status="error"; self.error=str(e)[:180]
        finally:
            if self.status!="error": self.status="offline"
    async def close(self):
        for g in self.client.guilds:
            if g.voice_client:
                try: await g.voice_client.disconnect(force=True)
                except: pass
        await self.client.close()
class Runtime:
    def __init__(self):
        self.loop=asyncio.new_event_loop(); self.ready=threading.Event(); self.live={}
        threading.Thread(target=self.worker,daemon=True).start(); self.ready.wait(8)
    def worker(self):
        asyncio.set_event_loop(self.loop); self.ready.set(); self.loop.run_forever()
    def call(self,coro,timeout=30): return asyncio.run_coroutine_threadsafe(coro,self.loop).result(timeout)
    def start(self,bid,name,token):
        old=self.live.get(bid)
        if old and old.task and not old.task.done(): return old
        b=Bot(bid,name,token); self.live[bid]=b; b.task=asyncio.run_coroutine_threadsafe(b.run(),self.loop); return b
    def stop(self,bid):
        b=self.live.get(bid)
        if b:
            self.call(b.close()); self.live.pop(bid,None)
    def snapshot(self,bid):
        b=self.live.get(bid)
        if not b: return {"status":"offline","username":"","guilds":[],"error":""}
        gs=[{"id":str(g.id),"name":g.name} for g in b.client.guilds] if b.client.is_ready() else []
        return {"status":b.status,"username":str(b.client.user) if b.client.user else "","guilds":gs,"error":b.error or ""}
rt=Runtime()
def owned_bot(bid):
    a=current()
    return next((b for b in owned_bots(a) if b["id"]==bid),None)
def bot_token(b): return fernet.decrypt(b["token"].encode()).decode()
@app.route("/",methods=["GET","POST"])
def login():
    if request.method=="POST":
        a=next((x for x in accounts() if x["username"]==request.form.get("username")),None)
        if a and check_password_hash(a["password"],request.form.get("password","")) and a["status"]=="active":
            session.clear(); session.update(aid=a["id"]); csrf(); return redirect(url_for("dashboard"))
        flash("Invalid login or account on hold")
    return render_template("login.html")
@app.route("/logout")
def logout(): session.clear(); return redirect("/")
@app.route("/dashboard")
@auth
def dashboard():
    a=current(); rows=[]
    for b in owned_bots(a):
        rows.append({**{k:b[k] for k in ("id","name")},**rt.snapshot(b["id"])})
    return render_template("dashboard.html",a=a,bots=rows,accounts=accounts() if a["role"]=="ADMIN" else [x for x in accounts() if x.get("parent")==a["id"]])
@app.route("/api/accounts",methods=["POST"])
@api
def account_create():
    a=current()
    if a["role"] not in ("ADMIN","RESELLER"): return jsonify(error="Not allowed"),403
    d=request.get_json() or {}; role=d.get("role","USER").upper()
    if a["role"]=="RESELLER": role="USER"
    if role not in ("USER","RESELLER"): return jsonify(error="Invalid role"),400
    name=str(d.get("username","")).strip(); pw=str(d.get("password",""))
    if len(name)<3 or len(pw)<8: return jsonify(error="Username 3+ chars; password 8+ chars"),400
    acc=accounts()
    if any(x["username"].lower()==name.lower() for x in acc): return jsonify(error="Username already exists"),409
    try: lim=int(d.get("bot_limit",0))
    except: lim=0
    maxlim=100 if a["role"]=="ADMIN" else limit_for(a)
    if a["role"]=="RESELLER":
        child_allocated=sum(int(x.get("bot_limit",0)) for x in acc if x.get("parent")==a["id"] and x.get("status")!="deleted")
        own_used=sum(1 for b in bots() if b.get("owner")==a["id"])
        maxlim=max(0,maxlim-child_allocated-own_used)
    if lim<0 or lim>maxlim: return jsonify(error=f"Available bot quota is 0 to {maxlim}"),400
    x={"id":uuid.uuid4().hex,"username":name,"password":generate_password_hash(pw),"role":role,"status":"active","bot_limit":lim,"announcement":bool(d.get("announcement",False)) if a["role"]=="ADMIN" else False,"parent":a["id"]}
    acc.append(x); save_accounts(acc); return jsonify(ok=True),201
@app.route("/api/accounts/<aid>/<action>",methods=["POST"])
@api
def account_action(aid,action):
    a=current()
    if a["role"]!="ADMIN": return jsonify(error="Admin only"),403
    acc=accounts(); x=next((x for x in acc if x["id"]==aid and aid!="owner"),None)
    if not x: return jsonify(error="Account not found"),404
    if action=="hold": x["status"]="hold"
    elif action=="activate": x["status"]="active"
    elif action=="delete":
        for b in [z for z in bots() if z["owner"]==aid]:
            try: rt.stop(b["id"])
            except: pass
        save_bots([z for z in bots() if z["owner"]!=aid]); acc.remove(x)
    else: return jsonify(error="Unknown action"),400
    save_accounts(acc); return jsonify(ok=True)
@app.route("/api/bots",methods=["POST"])
@api
def bot_add():
    a=current(); d=request.get_json() or {}; name=str(d.get("name","")).strip()[:60]; token=str(d.get("token","")).strip()
    mine=[b for b in owned_bots(a) if b["owner"]==a["id"]]
    if len(mine)>=limit_for(a): return jsonify(error="Your bot limit is reached"),400
    if not name or len(token)<30 or any(c.isspace() for c in token): return jsonify(error="Enter bot name and valid Discord bot token"),400
    entry={"id":uuid.uuid4().hex,"owner":a["id"],"name":name,"token":fernet.encrypt(token.encode()).decode()}
    allb=bots()
    if any(fernet.decrypt(x["token"].encode()).decode()==token for x in allb): return jsonify(error="Token already added"),409
    allb.append(entry); save_bots(allb); return jsonify(ok=True),201
@app.route("/api/bots/<bid>/<action>",methods=["POST"])
@api
def bot_action(bid,action):
    b=owned_bot(bid)
    if not b: return jsonify(error="Bot not found"),404
    try:
        if action=="start": rt.start(bid,b["name"],bot_token(b))
        elif action=="stop": rt.stop(bid)
        elif action=="delete":
            try: rt.stop(bid)
            except: pass
            save_bots([x for x in bots() if x["id"]!=bid])
        else: return jsonify(error="Unknown action"),400
        return jsonify(ok=True)
    except Exception as e: return jsonify(error=str(e)),400
@app.route("/api/bots/<bid>/channels")
@auth
def channels(bid):
    b=owned_bot(bid); live=rt.live.get(bid)
    if not b or not live or not live.client.is_ready(): return jsonify(error="Start bot first"),400
    gid=request.args.get("guild_id","")
    g=live.client.get_guild(int(gid)) if gid.isdigit() else None
    if not g: return jsonify(error="Server not found"),404
    return jsonify(channels=[{"id":str(c.id),"name":c.name,"type":"voice" if isinstance(c,discord.VoiceChannel) else "text"} for c in g.channels if isinstance(c,(discord.VoiceChannel,discord.TextChannel))])
@app.route("/api/bots/<bid>/voice/<action>",methods=["POST"])
@api
def voice(bid,action):
    b=owned_bot(bid); live=rt.live.get(bid); d=request.get_json() or {}
    if not b or not live or not live.client.is_ready(): return jsonify(error="Start bot first"),400
    async def go():
        g=live.client.get_guild(int(d.get("guild_id",0)))
        if not g: raise ValueError("Server not found")
        if action=="leave":
            if g.voice_client: await g.voice_client.disconnect(force=True)
            return
        ch=g.get_channel(int(d.get("channel_id",0)))
        if not isinstance(ch,discord.VoiceChannel): raise ValueError("Choose a voice channel")
        if g.voice_client: await g.voice_client.move_to(ch)
        else: await ch.connect()
    try: rt.call(go()); return jsonify(ok=True)
    except Exception as e: return jsonify(error=str(e)),400
@app.route("/api/bots/<bid>/play",methods=["POST"])
@api
def play(bid):
    b=owned_bot(bid); live=rt.live.get(bid); d=request.get_json() or {}
    if not b or not live or not live.client.is_ready(): return jsonify(error="Start bot first"),400
    source=str(d.get("source","")).strip(); title=str(d.get("title","Track"))[:100]
    filt=d.get("filter","clear")
    filters={"clear":"","loud":"","blast":"acompressor","pungi":"highpass=f=500,lowpass=f=2500","siren":"tremolo=f=8:d=0.8","speaker":"acompressor=threshold=0.08"}
    if filt not in filters: return jsonify(error="Invalid filter"),400
    try: volume=max(1,min(20000,int(d.get("volume",10000))))/10000
    except: volume=1.0
    gid=str(d.get("guild_id",""))
    async def go():
        g=live.client.get_guild(int(gid))
        if not g or not g.voice_client: raise ValueError("Join a voice channel first")
        if source.startswith("http"):
            u=urlparse(source)
            if u.scheme!="https": raise ValueError("Use HTTPS media URL")
            if u.hostname and (u.hostname.endswith("youtube.com") or u.hostname.endswith("youtu.be")):
                with yt_dlp.YoutubeDL({"format":"bestaudio/best","quiet":True,"no_warnings":True}) as ydl:
                    info=ydl.extract_info(source,download=False)
                    inp=info.get("url")
                    if not inp: raise ValueError("Could not resolve this YouTube video")
            else: inp=source
        else:
            p=(UP/secure_filename(source)).resolve()
            if UP.resolve() not in p.parents or not p.exists(): raise ValueError("Upload file first")
            inp=str(p)
        before="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5" if source.startswith("https://") else ""
        af=f"volume={volume:.3f}" + (f",{filters[filt]}" if filters[filt] else "")
        opts=f'-vn -af "{af}"'
        audio=discord.FFmpegPCMAudio(inp,before_options=before,options=opts)
        if g.voice_client.is_playing(): g.voice_client.stop()
        g.voice_client.play(audio)
    try: rt.call(go()); return jsonify(ok=True,playing=title)
    except Exception as e: return jsonify(error=str(e)),400
@app.route("/api/upload",methods=["POST"])
@api
def upload():
    f=request.files.get("file")
    if not f: return jsonify(error="Choose a file"),400
    ext=Path(f.filename).suffix.lower()
    if ext not in (".mp3",".wav",".ogg",".m4a",".flac"): return jsonify(error="Unsupported audio format"),400
    name=secrets.token_hex(8)+ext; f.save(UP/name); return jsonify(filename=name)
@app.route("/api/bots/<bid>/announce",methods=["POST"])
@api
def announce(bid):
    a=current(); b=owned_bot(bid); live=rt.live.get(bid); d=request.get_json() or {}
    if not a.get("announcement") and a["role"]!="ADMIN": return jsonify(error="Announcement feature not enabled for this account"),403
    if not b or not live or not live.client.is_ready(): return jsonify(error="Start bot first"),400
    gid=str(d.get("guild_id","")); cid=str(d.get("channel_id","")); msg=str(d.get("message","")).strip()
    try: count=max(1,min(20,int(d.get("count",1)))); delay=max(5,min(3600,int(d.get("delay",5))))
    except: return jsonify(error="Invalid count/delay"),400
    if not msg or len(msg)>1800: return jsonify(error="Message must be 1-1800 characters"),400
    async def send():
        g=live.client.get_guild(int(gid)); ch=g.get_channel(int(cid)) if g else None
        if not isinstance(ch,discord.TextChannel): raise ValueError("Text channel not found")
        if not ch.permissions_for(g.me).send_messages: raise ValueError("Bot cannot send messages here")
        for i in range(count):
            await ch.send(msg)
            if i<count-1: await asyncio.sleep(delay)
    # Run as background coroutine; enforce a minimum delay to avoid spam.
    asyncio.run_coroutine_threadsafe(send(),rt.loop)
    return jsonify(ok=True,scheduled=count,minimum_delay=5)
@app.route("/api/status")
@auth
def status():
    return jsonify(bots=[{"id":b["id"],**rt.snapshot(b["id"])} for b in owned_bots(current())])
if __name__=="__main__": app.run(host=os.getenv("HOST","127.0.0.1"),port=int(os.getenv("PORT","2000")),debug=False,threaded=True)
