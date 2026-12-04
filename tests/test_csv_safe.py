# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,logging,csv,io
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
D.DB_PATH=os.path.join(tempfile.mkdtemp(),'x.db'); D.init_db(); D.create_first_admin('admin','admin123','Admin')
EVIL_NAME='=HYPERLINK("http://evil/","x")'; EVIL_USER='@evil'
D.create_user('mgr','pw12345','Mgr','manager')
D.create_user(EVIL_USER,'pw12345',EVIL_NAME,'staff',hourly_rate=10.0)
D.create_user('plain','pw12345','Plain Person','staff',hourly_rate=10.0)
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def rec(u,notes):
    rid=D.clock_in(uid(u)); D.clock_out(rid,0,notes)
NOTES=['=1+1','+1','-1','@SUM(A1)','\tTAB','\rCR','normal note','']
for t in NOTES: rec('plain',t)
rec(EVIL_USER,'x')
t=A.app.test_client()
with t.session_transaction() as s: s['user_id']=uid('mgr')
today=date.today(); a=(today-timedelta(days=1)).isoformat(); b=(today+timedelta(days=1)).isoformat()
def parse(resp): return list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
r=t.get(f'/reports/timeclock-csv?start_date={a}&end_date={b}'); ck('timeclock csv 200',r.status_code==200)
rows=parse(r); body=rows[1:]
notes=[x[7] for x in body if x[2]=='plain']
ck('dangerous notes are neutralised (start with an apostrophe)',all(x.startswith("'") for x in notes if x[:1] in ('=','+','-','@','\t','\r') or x.startswith("'")) and sum(x.startswith("'") for x in notes)==6,notes)
ck('no cell in the file starts with = + - @',not any(c[:1] in ('=','+','-','@','\t','\r') for row in body for c in row),[c for row in body for c in row if c[:1] in ('=','+','-','@')])
ck('original text preserved after the apostrophe',"'=1+1" in notes and "'@SUM(A1)" in notes)
ck('normal note and empty note unchanged',"normal note" in notes and '' in notes)
ck('evil name + username neutralised in timeclock csv',any(x[1]=="'"+EVIL_NAME and x[2]=="'"+EVIL_USER for x in body),[x[1:3] for x in body])
ck('plain name/username untouched',any(x[1]=='Plain Person' and x[2]=='plain' for x in body))
ck('hours column still numeric',all(x[6].replace('.','',1).isdigit() for x in body if x[6]),[x[6] for x in body])
r=t.get(f'/reports/payroll-csv?start_date={a}&end_date={b}'); ck('payroll csv 200',r.status_code==200)
rows=parse(r); data=[x for x in rows if len(x)>=10 and x[9]!='Period' and x[0]]
ck('payroll: evil name + username neutralised',any(x[0]=="'"+EVIL_NAME and x[1]=="'"+EVIL_USER for x in data),[x[:2] for x in data])
ck('payroll: no data row cell starts with = + - @',not any(c[:1] in ('=','+','@') for x in data for c in x[:2]))
ck('payroll: plain employee untouched, money columns numeric',any(x[0]=='Plain Person' and x[2]=='10.00' for x in data))
print(f'\n{n[0]-len(fails)}/{n[0]} passed'); sys.exit(1 if fails else 0)
