# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,re,sqlite3
d=sys.argv[1]; os.chdir(d); sys.path.insert(0,d)
db=os.path.join(tempfile.mkdtemp(),'s.db'); os.environ['BARBOARD_DB']=db
import app as A, database as D
A.app.config.update(TESTING=True,SESSION_COOKIE_SECURE=False,WTF_CSRF_ENABLED=True)
fails=[];n=[0]
def ck(label,cond,extra=''):
    n[0]+=1; print(('PASS ' if cond else 'FAIL ')+label+(' '+str(extra) if not cond else ''))
    if not cond: fails.append(label)
def tok(c,path):
    r=c.get(path,follow_redirects=True); m=re.search(r'name="csrf_token" value="([^"]+)"',r.get_data(as_text=True)); return m.group(1) if m else None
c=A.app.test_client()
ck('no default admin seeded',not D.has_users())
ck('init_db twice still no users',(D.init_db(),not D.has_users())[1])
for path in ('/','/dashboard','/schedule','/users','/timeclock'):
    r=c.get(path); ck(f'GET {path} -> /setup',r.status_code==302 and r.headers['Location'].endswith('/setup'),(r.status_code,r.headers.get('Location')))
ck('static not redirected',c.get('/static/style.css').status_code==200)
r=c.get('/setup'); ck('GET /setup 200 form',r.status_code==200 and b'Create owner account' in r.data)
ck('admin/admin123 login impossible',not D.has_users() and D.get_user_by_username('admin') is None)
t=tok(c,'/setup')
def post(client,**kw): return client.post('/setup',data={'csrf_token':t,**kw})
r=post(c,full_name='',username='',password='',confirm_password=''); ck('empty rejected',b'required' in r.data and not D.has_users())
r=post(c,full_name='Owner',username='owner',password='abc',confirm_password='abc'); ck('short pw rejected',b'at least 6' in r.data and not D.has_users())
r=post(c,full_name='Owner',username='owner',password='secret1',confirm_password='secret2'); ck('mismatch rejected',b'do not match' in r.data and not D.has_users())
ck('form keeps name/username after error',b'value="owner"' in r.data and b'value="Owner"' in r.data)
# no CSRF token -> rejected
try:
    r=c.post('/setup',data={'full_name':'Owner','username':'owner','password':'secret1','confirm_password':'secret1'}); rej=r.status_code==400
except Exception as e: rej='CSRF' in type(e).__name__
ck('POST without csrf rejected',rej and not D.has_users())
# non-local client blocked
r=c.get('/setup',environ_overrides={'REMOTE_ADDR':'192.168.1.50'}); ck('LAN client blocked (403)',r.status_code==403 and b'must be done on the computer' in r.data)
r=c.post('/setup',data={'csrf_token':t,'full_name':'Evil','username':'evil','password':'secret1','confirm_password':'secret1'},environ_overrides={'REMOTE_ADDR':'192.168.1.50'}); ck('LAN client cannot create owner',not D.has_users())
os.environ['ALLOW_REMOTE_SETUP']='1'
r=c.get('/setup',environ_overrides={'REMOTE_ADDR':'192.168.1.50'}); ck('ALLOW_REMOTE_SETUP=1 lets LAN in',r.status_code==200)
del os.environ['ALLOW_REMOTE_SETUP']
# success
r=post(c,full_name='Owner',username='owner',password='secret1',confirm_password='secret1')
ck('success redirects to dashboard',r.status_code==302 and r.headers['Location'].endswith('/dashboard'),(r.status_code,r.headers.get('Location')))
u=D.get_user_by_username('owner'); ck('owner is admin & active',u and u['role']=='admin' and u['active'] and u['full_name']=='Owner')
ck('password stored hashed & works',D.check_password('secret1',u['password']) and u['password']!='secret1')
ck('only one user',sqlite3.connect(db).execute('select count(*) from users').fetchone()[0]==1)
r=c.get('/dashboard'); ck('auto-logged-in, dashboard 200',r.status_code==200)
# setup locked afterwards
c2=A.app.test_client(); r=c2.get('/setup'); ck('/setup after setup -> login',r.status_code==302 and r.headers['Location'].endswith('/'),r.headers.get('Location'))
t2=tok(c2,'/'); r=c2.post('/setup',data={'csrf_token':t2,'full_name':'X','username':'x','password':'secret1','confirm_password':'secret1'}); ck('second setup POST cannot add user',sqlite3.connect(db).execute('select count(*) from users').fetchone()[0]==1)
r=c2.get('/dashboard'); ck('logged-out visitor goes to login not setup',r.status_code==302 and '/setup' not in r.headers['Location'])
r=c2.post('/',data={'csrf_token':t2,'username':'owner','password':'secret1'}); ck('owner can log in normally',r.status_code==302 and r.headers['Location'].endswith('/dashboard'))
ck('admin/admin123 not valid',D.get_user_by_username('admin') is None)
# race: two creators, one wins
db2=os.path.join(tempfile.mkdtemp(),'r.db'); D.DB_PATH=db2; D.init_db()
a=D.create_first_admin('a','secret1','A'); b=D.create_first_admin('b','secret1','B'); ck('atomic: second create_first_admin returns None',a and b is None,(a,b))
# existing database that already has admin/admin123 is untouched
db3=os.path.join(tempfile.mkdtemp(),'o.db'); D.DB_PATH=db3; D.init_db(); sqlite3.connect(db3).execute("insert into users(username,password,full_name,role) values('admin',?, 'Administrator','admin')",(D.hash_password('admin123'),)).connection.commit()
ck('existing install keeps its users, init_db adds none',(D.init_db(),D.has_users() and sqlite3.connect(db3).execute('select count(*) from users').fetchone()[0]==1)[1])
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
