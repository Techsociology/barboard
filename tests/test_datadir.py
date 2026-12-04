# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
# // Windows needs SYSTEMROOT (and friends) in a stripped child env, or sockets fail with WinError 10106 //
SYS={k:_os.environ[k] for k in ('SYSTEMROOT','WINDIR','TEMP','TMP') if k in _os.environ}
import subprocess,sys,os,tempfile,json
root=sys.argv[1]
tmp=tempfile.mkdtemp()
proj=root
exe_portable=os.path.join(tmp,'portable');os.makedirs(exe_portable)
exe_installed=os.path.join(tmp,'ProgramFiles','BarBoard');os.makedirs(exe_installed)
open(os.path.join(exe_installed,'Uninstall.exe'),'w').close()
appdata=os.path.join(tmp,'AppData','Roaming')
fails=[];n=[0]
def run(label,frozen=None,env=None,pre=None,expect_db=None,expect_dir=None,expect_warn=None):
    e={**SYS,'PATH':os.environ['PATH'],'HOME':tmp}
    e.update(env or {})
    code=f"""
import sys,os,json
{'sys.frozen=True; sys.executable=' + repr(os.path.join(frozen,'BarBoard.exe')) if frozen else ''}
sys.path.insert(0,{root!r}); os.chdir({root!r})
import database as D
print(json.dumps({{'db':D.DB_PATH,'dir':D.get_data_dir(),'warn':D.stray_db_warning()}}))
"""
    r=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,env=e,cwd=tmp)
    n[0]+=1
    try: out=json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: print('FAIL',label,r.stderr[-300:]);fails.append(label);return None
    ok=True;why=[]
    if expect_db is not None and os.path.abspath(out['db'])!=os.path.abspath(expect_db): ok=False;why.append(f"db={out['db']} want {expect_db}")
    if expect_dir is not None and os.path.abspath(out['dir'])!=os.path.abspath(expect_dir): ok=False;why.append(f"dir={out['dir']} want {expect_dir}")
    if expect_warn is not None and bool(out['warn'])!=expect_warn: ok=False;why.append(f"warn={out['warn']}")
    print(('PASS ' if ok else 'FAIL ')+label+('' if ok else '  '+'; '.join(why)))
    if not ok: fails.append(label)
    return out
db_proj=os.path.join(proj,'barboard.db')
run('dev: python app.py -> project folder',expect_db=db_proj,expect_dir=proj)
run('dev + stale BARBOARD_DATA -> IGNORED, still project folder',env={'BARBOARD_DATA':os.path.join(appdata,'BarBoard')},expect_db=db_proj,expect_dir=proj)
run('portable exe + stale BARBOARD_DATA -> IGNORED, exe folder',frozen=exe_portable,env={'APPDATA':appdata,'BARBOARD_DATA':os.path.join(appdata,'BarBoard')},expect_db=os.path.join(exe_portable,'barboard.db'))
run('dev + BARBOARD_DB -> exact file, key/log dir follows',env={'BARBOARD_DB':os.path.join(tmp,'x','my.db')},expect_db=os.path.join(tmp,'x','my.db'),expect_dir=os.path.join(tmp,'x'))
run('portable exe (no Uninstall.exe) -> exe folder, even with APPDATA set',frozen=exe_portable,env={'APPDATA':appdata},expect_db=os.path.join(exe_portable,'barboard.db'),expect_warn=False)
run('installed exe, NO env var at all -> %APPDATA%\\BarBoard (the bug)',frozen=exe_installed,env={'APPDATA':appdata},expect_db=os.path.join(appdata,'BarBoard','barboard.db'),expect_warn=False)
run('installed exe + legacy BARBOARD_DATA -> still AppData',frozen=exe_installed,env={'APPDATA':appdata,'BARBOARD_DATA':os.path.join(appdata,'BarBoard')},expect_db=os.path.join(appdata,'BarBoard','barboard.db'))
run('installed exe, APPDATA missing -> falls back to exe folder (no crash)',frozen=exe_installed,env={},expect_db=os.path.join(exe_installed,'barboard.db'))
# stray database next to an installed exe
open(os.path.join(exe_installed,'barboard.db'),'w').close()
o=run('installed exe with a stray barboard.db beside it -> warns, uses AppData',frozen=exe_installed,env={'APPDATA':appdata},expect_db=os.path.join(appdata,'BarBoard','barboard.db'),expect_warn=True)
print('   warning text:',o and o['warn'])
os.remove(os.path.join(exe_installed,'barboard.db'))
run('dev run is not affected by an exe-folder database',expect_db=db_proj,expect_warn=False)
# ---- app.py: DB + secret key + log all land together (installed mode, no env)
code=f"""
import sys,os
sys.frozen=True; sys.executable={os.path.join(exe_installed,'BarBoard.exe')!r}
sys.path.insert(0,{root!r}); os.chdir({root!r})
import database as D, app as A
D.init_db()
print(sorted(os.listdir({os.path.join(appdata,'BarBoard')!r})))
"""
r=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,env={**SYS,'PATH':os.environ['PATH'],'HOME':tmp,'APPDATA':appdata},cwd=tmp)
files=r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:]
n[0]+=1
ok=all(x in files for x in('barboard.db','.secret_key','barboard.log'))
print(('PASS ' if ok else 'FAIL ')+'installed mode: db + .secret_key + barboard.log all in AppData ->',files)
if not ok: fails.append('together')
n[0]+=1
leak=[f for f in os.listdir(exe_installed) if f!='Uninstall.exe']
print(('PASS ' if not leak else 'FAIL ')+'nothing written beside the installed exe',leak)
if leak: fails.append('leak')
logtxt=open(os.path.join(appdata,'BarBoard','barboard.log')).read()
n[0]+=1;ok='Data folder:' in logtxt;print(('PASS ' if ok else 'FAIL ')+'startup log records the data folder');ok or fails.append('log')
print(f"\n{n[0]-len(fails)}/{n[0]} passed")
sys.exit(1 if fails else 0)
