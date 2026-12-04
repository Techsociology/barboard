# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
# // Windows needs SYSTEMROOT (and friends) in a stripped child env, or sockets fail with WinError 10106 //
SYS={k:_os.environ[k] for k in ('SYSTEMROOT','WINDIR','TEMP','TMP') if k in _os.environ}
import sys,os,tempfile,subprocess,sqlite3,re,time,socket,threading,urllib.request,urllib.parse,urllib.error
root=sys.argv[1]; os.chdir(root); sys.path.insert(0,root)
import database as D
fails=[];n=[0]
def ck(label,cond,extra=''):
    n[0]+=1; print(('PASS ' if cond else 'FAIL ')+label+(' '+str(extra)[:400] if not cond else ''))
    if not cond: fails.append(label)
def mkdb(users):
    p=os.path.join(tempfile.mkdtemp(),'barboard.db'); D.DB_PATH=p; D.init_db()
    for u,role,active in users:
        sqlite3.connect(p).execute("insert into users(username,password,full_name,role,active) values(?,?,?,?,?)",(u,D.hash_password('oldpass1'),u.title(),role,active)).connection.commit()
    return p
def pwok(db,u,pw):
    row=sqlite3.connect(db).execute("select password from users where username=?",(u,)).fetchone(); return D.check_password(pw,row[0])
def start(db,stdin_lines,args=(),entry='app.py'):
    p=subprocess.Popen([sys.executable,'-u',entry,'--reset-password','--no-browser',*args],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,
        env={**SYS,'PATH':os.environ['PATH'],'HOME':os.path.dirname(db),'BARBOARD_DB':db},cwd=root)
    p.stdin.write(stdin_lines); p.stdin.flush()
    out=[];url=None;t0=time.time()
    while time.time()-t0<15:
        line=p.stdout.readline()
        if not line: break
        out.append(line)
        m=re.search(r'(http://\S+/reset/\S+)',line)
        if m: url=m.group(1); break
    return p,url,''.join(out)
def finish(p):
    if p.stdin and p.stdin.closed: p.stdin=None   # // py3.12: communicate() flushes stdin and fails if the test already closed it //
    try: o=p.communicate(timeout=10)[0]
    except subprocess.TimeoutExpired: p.kill(); o=p.communicate()[0]+'[KILLED]'
    return p.returncode,o
def post(url,data,raw=False):
    req=urllib.request.Request(url,data=urllib.parse.urlencode(data).encode(),method='POST')
    try:
        r=urllib.request.urlopen(req,timeout=5); return r.status,r.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()
def get(url):
    try:
        r=urllib.request.urlopen(url,timeout=5); return r.status,r.read().decode(),r.headers
    except urllib.error.HTTPError as e: return e.code,e.read().decode(),e.headers
files0=set(os.listdir(root))

# 1 missing db
d=os.path.join(tempfile.mkdtemp(),'nope','barboard.db'); os.makedirs(os.path.dirname(d))
p,url,out=start(d,'owner\n'); rc,o=finish(p)
ck('missing DB -> exit 1, says so, nothing created',rc==1 and 'No database found' in out+o and not os.path.exists(d),(rc,out,o))

# 2 happy path
db=mkdb([('owner','admin',1),('bob','staff',1),('mia','manager',1)])
sqlite3.connect(db).execute("update users set failed_attempts=5, locked_until='2099-01-01 00:00:00' where username='owner'").connection.commit()
p,url,out=start(db,'owner\n')
ck('terminal asked for username, printed a link',url is not None and 'Admin username' in out,out)
ck('link is on 127.0.0.1 only',url.startswith('http://127.0.0.1:'),url)
code,page,hdr=get(url)
ck('page 200 shows the username',code==200 and 'owner' in page,code)
ck('username is NOT an editable field',not re.search(r'<input[^>]*name="(username|user)"',page))
ck('has new password + confirm fields',page.count('type="password"')==2)
ck('page not cached / framed',hdr.get('Cache-Control')=='no-store' and hdr.get('X-Frame-Options')=='DENY')
ck('stylesheet is served',get(url.split('/reset/')[0]+'/static/style.css')[0]==200)
base=url.split('/reset/')[0]
ck('static path traversal blocked',get(base+'/static/../database.py')[0]==404 and get(base+'/static/%2e%2e/database.py')[0]==404)
ck('only css/fonts served from static',get(base+'/static/app.js')[0]==404)
ck('wrong token -> 404',get(base+'/reset/wrongtoken')[0]==404 and get(base+'/')[0]==404)
tok=url.rsplit('/',1)[1]
ck('POST wrong token -> 404, nothing changes',post(base+'/reset/nope',{'token':tok,'password':'newsecret1','confirm_password':'newsecret1'})[0]==404 and pwok(db,'owner','oldpass1'))
ck('POST wrong hidden token -> 403',post(url,{'token':'bad','password':'newsecret1','confirm_password':'newsecret1'})[0]==403 and pwok(db,'owner','oldpass1'))
c,body=post(url,{'token':tok,'password':'abc','confirm_password':'abc'}); ck('short password rejected, page stays',c==200 and 'at least 6' in body and pwok(db,'owner','oldpass1'))
c,body=post(url,{'token':tok,'password':'newsecret1','confirm_password':'different'}); ck('mismatch rejected',c==200 and 'do not match' in body and pwok(db,'owner','oldpass1'))
ck('process still waiting after bad attempts',p.poll() is None)
c,body=post(url,{'token':tok,'username':'bob','password':'newsecret1','confirm_password':'newsecret1'})
ck('success page; posted "username=bob" ignored',c==200 and 'Password updated' in body)
rc,o=finish(p)
ck('command exits 0 and says updated',rc==0 and "Password updated for 'owner'" in o,(rc,o))
ck('owner has new password; old gone',pwok(db,'owner','newsecret1') and not pwok(db,'owner','oldpass1'))
ck('bob (staff) untouched',pwok(db,'bob','oldpass1'))
ck('manager untouched',pwok(db,'mia','oldpass1'))
row=sqlite3.connect(db).execute("select failed_attempts,locked_until from users where username='owner'").fetchone(); ck('lockout cleared',row==(0,None),row)
ck('password never printed',all('newsecret1' not in x for x in (out,o)))
_au=sqlite3.connect(db).execute("select actor_name,actor_id,action,summary from audit_log where action='user.reset_password'").fetchall()
ck('reset recorded in the audit log as System (command line)',len(_au)==1 and _au[0][0]=='System (command line)' and _au[0][1] is None and "'owner'" in _au[0][3],_au)
ck('audit entry does not contain the password',all('newsecret1' not in str(x) for x in _au))
ck('server is gone after success',get(url)[0] if False else (lambda: (lambda s: (s.settimeout(1), s.connect_ex(('127.0.0.1',int(base.rsplit(':',1)[1])))!=0)[1])(socket.socket()))())

# 3 non-admin / unknown usernames refused (3 tries, no server)
db=mkdb([('owner','admin',1),('bob','staff',1),('mia','manager',1)])
p,url,out=start(db,'bob\nmia\nnobody\n'); rc,o=finish(p)
ck('staff, manager and unknown names all refused; exit 1; no link',url is None and rc==1 and 'no admin account' in (out+o).lower() and 'Nothing was changed' in out+o,(rc,out,o))
ck('refusal does not reveal which names exist',(out+o).lower().count('no admin account')==3)
ck('passwords untouched',pwok(db,'bob','oldpass1') and pwok(db,'owner','oldpass1'))
# case-insensitive
p,url,out=start(db,'OWNER\n'); ck('admin username case-insensitive',url is not None); p.kill(); p.communicate()
# blank lines don't crash
p,url,out=start(db,'\n\nowner\n'); ck('blank input retried',url is not None,out); p.kill(); p.communicate()

# 4 suspended admin gets re-activated
db=mkdb([('owner','admin',0)])
p,url,out=start(db,'owner\n'); tok=url.rsplit('/',1)[1]
post(url,{'token':tok,'password':'newsecret1','confirm_password':'newsecret1'}); rc,o=finish(p)
ck('suspended admin re-activated',rc==0 and sqlite3.connect(db).execute("select active from users where username='owner'").fetchone()[0]==1 and 're-activated' in o,o)

# 5 network exposure: default refuses LAN address, --host opens it
def lan_ip():
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('10.255.255.255',1)); ip=s.getsockname()[0]; s.close(); return ip
    except OSError: return None
ip=lan_ip(); print('  (non-loopback address of this machine:',ip,')')
db=mkdb([('owner','admin',1)])
p,url,out=start(db,'owner\n'); port=url.split(':')[2].split('/')[0]; tok=url.rsplit('/',1)[1]
if ip and ip!='127.0.0.1':
    s=socket.socket(); s.settimeout(2); refused=s.connect_ex((ip,int(port)))!=0; s.close()
    ck('default: NOT reachable via the machine\'s network address',refused,ip)
else: print('SKIP default-network check (no non-loopback address)')
ck('default: no warning, says this computer only','this computer only' in out and 'WARNING' not in out,out)
p.kill(); p.communicate()
p,url,out=start(db,'owner\n',args=('--host','0.0.0.0'))
ck('--host 0.0.0.0: prints WARNING',url is not None and 'WARNING' in out,out)
if ip and ip!='127.0.0.1':
    ck('--host 0.0.0.0: reachable via network address',get(url.replace('127.0.0.1',ip))[0]==200 if '127.0.0.1' in url else get(url)[0]==200,url)
else: print('SKIP exposed-network check')
p.kill(); p.communicate()
# explicit port + port clash
sock=socket.socket(); sock.bind(('127.0.0.1',0)); busy=sock.getsockname()[1]; sock.listen(1)
p,url,out=start(db,'owner\n',args=('--port',str(busy))); rc,o=finish(p)
ck('port already in use -> clean error, exit 1',rc==1 and 'Could not open the reset page' in out+o and url is None,(rc,out,o)); sock.close()
p,url,out=start(db,'owner\n',args=('--bogus',)); rc,o=finish(p); ck('unknown option -> usage, exit 2',rc==2 and 'Usage' in out+o,(rc,out,o))

# 6 cancel (Ctrl+C) changes nothing
import signal
db=mkdb([('owner','admin',1)])
# // Windows can't send SIGINT to a child (send_signal only does CTRL_C_EVENT to a console group): skipped there //
CTRLC=sys.platform!='win32'
if not CTRLC: print('SKIP  Ctrl+C checks (not testable on Windows)')
if CTRLC:
    p,url,out=start(db,'owner\n'); p.send_signal(signal.SIGINT); rc,o=finish(p)
    ck('Ctrl+C: exit 1, nothing changed',rc==1 and 'Nothing was changed' in o and pwok(db,'owner','oldpass1'),(rc,o))

# 6b Ctrl+C at the username prompt
db=mkdb([('owner','admin',1)])
if CTRLC:
    pp=subprocess.Popen([sys.executable,'-u','app.py','--reset-password','--no-browser'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env={**SYS,'PATH':os.environ['PATH'],'HOME':os.path.dirname(db),'BARBOARD_DB':db},cwd=root)
    time.sleep(1.5); pp.send_signal(signal.SIGINT); rc,o=finish(pp)
    ck('Ctrl+C at username prompt: clean exit, no traceback',rc==1 and 'Traceback' not in o and 'Cancelled' in o,(rc,o))
pp=subprocess.Popen([sys.executable,'-u','app.py','--reset-password','--no-browser'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env={**SYS,'PATH':os.environ['PATH'],'HOME':os.path.dirname(db),'BARBOARD_DB':db},cwd=root)
pp.stdin.close(); rc,o=finish(pp); ck('closed stdin: clean exit, no traceback',rc==1 and 'Traceback' not in o,(rc,o))
# 7 side effects / entry points
ck('no stray files in project folder',set(os.listdir(root))-files0<={'__pycache__'},set(os.listdir(root))-files0)
db=mkdb([('owner','admin',1)])
p,url,out=start(db,'owner\n',entry='launcher.py'); ok=url is not None
if ok:
    tok=url.rsplit('/',1)[1]; post(url,{'token':tok,'password':'newsecret1','confirm_password':'newsecret1'})
rc,o=finish(p); ck('launcher.py --reset-password works the same',ok and rc==0 and pwok(db,'owner','newsecret1'),(out,o))
r=subprocess.run([sys.executable,'-c','import app'],capture_output=True,text=True,env={**SYS,'PATH':os.environ['PATH'],'HOME':tempfile.mkdtemp(),'BARBOARD_DB':mkdb([('owner','admin',1)])},cwd=root)
ck('import app still fine',r.returncode==0,r.stderr[-300:])
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
