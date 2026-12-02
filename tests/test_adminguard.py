# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,logging
root=sys.argv[1]; os.chdir(root); sys.path.insert(0,root)
os.environ['BARBOARD_DB']=os.path.join(tempfile.mkdtemp(),'o.db')
import database as D, app as A
A.app.config.update(TESTING=False,WTF_CSRF_ENABLED=False,SESSION_COOKIE_SECURE=False,PROPAGATE_EXCEPTIONS=False)
logging.disable(logging.CRITICAL)
fails=[];n=[0]
@A.app.route('/_boom')
def _boom(): raise RuntimeError('boom')
def ck(l,c,x=''):
    n[0]+=1; print(('PASS ' if c else 'FAIL ')+l+(' '+str(x)[:300] if not c else ''))
    if not c: fails.append(l)
def fresh():
    D.DB_PATH=os.path.join(tempfile.mkdtemp(),'x.db'); D.init_db(); D.create_first_admin('admin','admin123','Admin')
def mkuser(u,r='staff'): D.create_user(u,'pw12345',u.title(),r)
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def client(u):
    t=A.app.test_client()
    with t.session_transaction() as s: s['user_id']=uid(u)
    return t
def admins():
    with D.get_conn() as c: return c.execute("select count(*) from users where role='admin' and active=1").fetchone()[0]

fresh(); mkuser('amy'); t=client('admin')
# ---- 404 / 405 / 400 handling
for url in ('/favicon.ico','/no/such/page','/open-shifts/9999/nope'):
    r=t.get(url); ck(f'404 for {url}',r.status_code==404,r.status_code)
r=t.post('/open-shifts'); ck('405 stays 405',r.status_code==405,r.status_code)
r=client('amy').get('/users'); ck('403 stays 403 (not 500)',r.status_code in (302,403),r.status_code)
# a real bug must still be a 500 and be logged
logging.disable(logging.NOTSET)
import io; buf=io.StringIO(); h=logging.StreamHandler(buf); logging.getLogger().addHandler(h)
r=t.get('/_boom'); ck('real exception is still 500',r.status_code==500,r.status_code)
ck('real exception is logged with traceback','boom' in buf.getvalue())
buf.truncate(0); t.get('/no/such/page'); ck('404 is not logged as an exception','Traceback' not in buf.getvalue() and 'Unhandled' not in buf.getvalue(),buf.getvalue()[:200])
logging.getLogger().removeHandler(h); logging.disable(logging.CRITICAL)

# ---- last-admin guard
fresh(); mkuser('amy'); a=uid('admin'); t=client('admin')
t.post(f'/users/{a}/deactivate'); ck('only admin: cannot deactivate self',admins()==1)
t.post(f'/users/{a}/delete'); ck('only admin: cannot delete self',admins()==1)
t.post(f'/users/{a}/edit',data=dict(full_name='Admin',role='staff',active='1')); ck('only admin: cannot demote',admins()==1)
t.post(f'/users/{a}/edit',data=dict(full_name='Admin',role='admin')); ck('only admin: cannot uncheck active',admins()==1)
ck('admin row unchanged',D.get_user_by_id(a)['role']=='admin' and D.get_user_by_id(a)['active']==1)
# second admin: now allowed
mkuser('bob','admin'); b=uid('bob'); ck('two admins',admins()==2)
t.post(f'/users/{b}/deactivate'); ck('can deactivate one of two',admins()==1)
# bob (inactive admin) may be deleted; remaining admin stays
t.post(f'/users/{b}/delete'); ck('inactive admin deletable',D.get_user_by_id(b) is None and admins()==1)
# DB-layer guard (races / future callers): direct calls must not strand the system
fresh(); a=uid('admin')
D.delete_user(a); ck('db.delete_user refuses last admin',admins()==1)
D.deactivate_user(a); ck('db.deactivate_user refuses last admin',admins()==1)
D.update_user(a,'Admin','staff','','','',1); ck('db.update_user refuses demoting last admin',admins()==1)
D.update_user(a,'Admin','admin','','','',0); ck('db.update_user refuses deactivating last admin',admins()==1)
D.update_user(a,'Renamed','admin','e@x.y','1','',1); ck('db.update_user still allows normal edits',D.get_user_by_id(a)['full_name']=='Renamed')
# mutual deletion race: both admins pass the route's pre-check, then both delete
fresh(); mkuser('bob','admin'); a,b=uid('admin'),uid('bob')
D.delete_user(a); D.delete_user(b); ck('mutual delete cannot leave zero admins',admins()==1,admins())
fresh(); mkuser('bob','admin'); a,b=uid('admin'),uid('bob')
D.deactivate_user(a); D.deactivate_user(b); ck('mutual deactivate cannot leave zero admins',admins()==1,admins())
fresh(); mkuser('bob','admin'); mkuser('cy'); c=uid('cy')
D.delete_user(c); ck('normal user still deletable',D.get_user_by_id(c) is None)
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
