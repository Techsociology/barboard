# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,logging,json,csv,io
from datetime import date,timedelta
root=sys.argv[1]; os.chdir(root); sys.path.insert(0,root)
os.environ['BARBOARD_DB']=os.path.join(tempfile.mkdtemp(),'o.db')
import database as D, app as A
A.app.config.update(TESTING=False,WTF_CSRF_ENABLED=False,SESSION_COOKIE_SECURE=False,PROPAGATE_EXCEPTIONS=False)
logging.disable(logging.CRITICAL)
fails=[];n=[0]
def ck(l,c,x=''):
    n[0]+=1; print(('PASS ' if c else 'FAIL ')+l+(' '+str(x)[:400] if not c else ''))
    if not c: fails.append(l)
def fresh():
    D.DB_PATH=os.path.join(tempfile.mkdtemp(),'x.db'); D.init_db(); D.create_first_admin('admin','admin123','Admin')
    for u,r in (('mgr','manager'),('amy','staff')): D.create_user(u,'pw12345',u.title(),r)
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def client(u):
    t=A.app.test_client()
    with t.session_transaction() as s: s['user_id']=uid(u)
    return t
def rows(resp):
    txt=resp.get_data(as_text=True); assert txt.startswith('﻿'); return list(csv.reader(io.StringIO(txt.lstrip('﻿'))))
def entries(action=None):
    with D.get_conn() as c: r=[dict(x) for x in c.execute("select * from audit_log order by id")]
    return [x for x in r if action is None or x['action']==action]

fresh(); adm=client('admin'); mgr=client('mgr')
for i in range(12): D.log_audit(uid('mgr'),'Mgr',f'shift.edit' if i%2 else 'time_record.edit',f'entry number {i}','shift',i,f'T{i}',{'changes':{'a':['x','y']}})
n_before=len(entries())
r=adm.get('/audit-log.csv')
ck('admin: 200 text/csv',r.status_code==200 and r.mimetype=='text/csv')
ck('download filename has today',f'audit-log-{date.today().isoformat()}.csv' in r.headers.get('Content-Disposition','') and 'attachment' in r.headers['Content-Disposition'])
ck('not cached',r.headers.get('Cache-Control')=='no-store')
ck('starts with a UTF-8 BOM (Excel)',r.get_data()[:3]==b'\xef\xbb\xbf')
data=rows(r); ck('header row',data[0]==['ID','When','Who','Area','Action','Target type','Target','Summary','Details (JSON)'],data[0])
ck('exactly one row per entry that existed',len(data)-1==n_before,(len(data)-1,n_before))
ids=[int(x[0]) for x in data[1:]]; ck('oldest first',ids==sorted(ids))
mine=[x for x in data[1:] if x[7].startswith('entry number')]; ck('all 12 of my entries present, in order',[x[7] for x in mine]==[f'entry number {i}' for i in range(12)])
ck('area is the readable name',{x[3] for x in mine}=={'Schedule','Time records'},{x[3] for x in mine})
ck('details column is valid JSON',json.loads(mine[0][8])=={'changes':{'a':['x','y']}})
ck('manager blocked',mgr.get('/audit-log.csv').status_code in (302,403))
ck('staff blocked',client('amy').get('/audit-log.csv').status_code in (302,403))
ck('anonymous blocked',A.app.test_client().get('/audit-log.csv').status_code in (302,401))
ck('read-only: POST refused',adm.post('/audit-log.csv').status_code==405)

# ---- it logs itself
e=entries('system.audit_export'); ck('export recorded in the audit log',len(e)>=1 and e[-1]['actor_name']=='Admin' and 'CSV' in e[-1]['summary'],e)
ck('...with entry count and no filters',json.loads(e[-1]['details'])['entries']==len(data)-1 and json.loads(e[-1]['details'])['filters']=={})
data2=rows(adm.get('/audit-log.csv')); ck('a later export contains the earlier export entry',any(x[4]=='system.audit_export' for x in data2[1:]))

# ---- filters match the page
r=rows(adm.get('/audit-log.csv?category=shift')); ck('category filter',len(r)-1==6 and {x[3] for x in r[1:]}=={'Schedule'},len(r))
r=rows(adm.get(f'/audit-log.csv?actor={uid("mgr")}')); ck('actor filter',len(r)-1==12 and all(x[2]=='Mgr' for x in r[1:]))
r=rows(adm.get('/audit-log.csv?q=NUMBER+7')); ck('search filter (case-insensitive)',len(r)==2 and r[1][7]=='entry number 7',r)
today=date.today().isoformat(); tom=(date.today()+timedelta(days=1)).isoformat()
ck('date filter',len(rows(adm.get(f'/audit-log.csv?from={today}&to={today}')))>12 and len(rows(adm.get(f'/audit-log.csv?from={tom}')))==1)
for bad in ('?category=bogus','?actor=abc','?from=garbage','?to=2026-13-45','?q='+'x'*5000,'?page=-1'):
    ck(f'bad input {bad[:20]} -> 200, not an error',adm.get('/audit-log.csv'+bad).status_code==200)
adm.get('/audit-log.csv?category=shift&q=entry'); e=entries('system.audit_export')[-1]
ck('filters recorded in the export entry',json.loads(e['details'])['filters']=={'area':'shift','search':'entry'} and 'filtered' in e['summary'],e)
ck('page link keeps the filters',b'audit-log.csv?category=shift' in adm.get('/audit-log?category=shift').get_data())
ck('page without filters links to the plain CSV',b'href="/audit-log.csv"' in adm.get('/audit-log').get_data())
ck('db cap works (oldest N)',len(D.export_audit_log(limit=5))==5 and D.export_audit_log(limit=5)[0]['id']==1)

# ---- spreadsheet formula injection + awkward text
fresh(); adm=client('admin')
nasty=['=HYPERLINK("http://evil","click")','+cmd|calc','-2+3','@SUM(A1)','\t=1+1']
for i,x in enumerate(nasty): D.log_audit(1,x,'user.edit',x,'user',i,x,{'note':x})
D.log_audit(1,'Normal','user.edit','Edited Dan\'s account: role: staff → manager; note "a, b"\nsecond line','user',1,'Dan')
D.log_audit(1,'پرنیا','user.edit','تغییر حساب علی','user',2,'علی')
d=rows(adm.get('/audit-log.csv'))
cells=[c for row in d[1:] for c in row]
ck('who/target/summary cells that start with = + - @ are neutralised',all(not c.startswith(('=','+','-','@','\t','\r')) for row in d[1:] for c in (row[2],row[4],row[5],row[6],row[7],row[8])),[c for c in cells if c.startswith(('=','+','-','@'))])
ck('...by a leading apostrophe, text otherwise intact',"'=HYPERLINK(" in cells[2] or any(c.startswith("'=HYPERLINK(") for c in cells))
ck('normal text is untouched',any(row[2]=='Normal' and row[6]=='Dan' for row in d[1:]))
ck('commas, quotes and newlines round-trip',any('note "a, b"\nsecond line' in row[7] for row in d[1:]))
ck('Persian text survives (UTF-8)',any(row[2]=='پرنیا' and row[6]=='علی' and 'تغییر حساب' in row[7] for row in d[1:]))
ck('numeric id and timestamp columns are plain',all(row[0].isdigit() and row[1][:2]=='20' for row in d[1:]))
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
