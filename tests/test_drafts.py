# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,shutil,sqlite3,logging
from datetime import date,datetime,timedelta
d=sys.argv[1];os.chdir(d);sys.path.insert(0,d)
tmp=tempfile.mkdtemp();dbp=os.path.join(tmp,'t.db');os.environ['BARBOARD_DB']=dbp
logging.disable(logging.CRITICAL)
fails=[];n=[0]
def check(name,cond,extra=''):
    n[0]+=1
    if not cond: fails.append(name+' '+str(extra))
    print(('PASS ' if cond else 'FAIL ')+name+(' '+str(extra) if (extra and not cond) else ''))
# ---------- 1. migration of a database created by the OLD code
if os.path.exists('/tmp/old.db'):
    mig=os.path.join(tmp,'mig.db');shutil.copy('/tmp/old.db',mig)
    before=sqlite3.connect(mig).execute("select count(*) from writeups").fetchone()[0]
    os.environ['BARBOARD_DB']=mig
import database as D
if os.path.exists('/tmp/old.db'):
    D.DB_PATH=mig; D.init_db()
    c=sqlite3.connect(mig);cols=[r[1] for r in c.execute("pragma table_info(writeups)")]
    st=dict(c.execute("select status,count(*) from writeups group by status").fetchall())
    check('migration adds status/reviewed_by/reviewed_at',all(x in cols for x in('status','reviewed_by','reviewed_at')),cols)
    check('migration keeps every old writeup as issued',st=={'issued':before} and before>0,(st,before))
    D.init_db()  # idempotent
    check('migration is idempotent',True)
# ---------- fresh DB
D.DB_PATH=dbp; D.init_db(); D.create_first_admin('admin','admin123','Administrator')
users={}
for u,r in [('mgr','manager'),('mgr2','manager'),('s1','staff'),('s2','staff'),('s3','staff')]:
    D.create_user(u,'pass1234',u.upper(),r,email=f'{u}@x.com',phone='5',pin='1111',hourly_rate=10.0)
con=sqlite3.connect(dbp);con.row_factory=sqlite3.Row
ids={r['username']:r['id'] for r in con.execute("select id,username from users")}
adm=ids['admin']
def notes_for(uid): return [r['message'] for r in con.execute("select message from notifications where user_id=?",(uid,))]
def row(q,*a): return con.execute(q,a).fetchone()
today=date.today();yest=today-timedelta(days=1);ws=D.get_week_start(yest)
def shift(u,day,st='09:00',en='17:00'): D.create_shift(ids[u],D.get_week_start(day).isoformat(),day.isoformat(),st,en,'Bartender','',adm)
D.update_writeup_settings(1,True,10,15)        # threshold 1: ONE effective writeup suspends
# ---------- 2. no-show -> draft only
shift('s1',yest)
out=D.auto_draft_noshow_writeups()
check('no-show creates exactly one draft',len(out)==1 and out[0][0]=='S1',out)
check('second run does not duplicate',D.auto_draft_noshow_writeups()==[])
w=row("select * from writeups where user_id=?",ids['s1'])
check('row stored as draft',w['status']=='draft' and w['late_minutes']==-1)
check('draft not counted',D.count_writeups(ids['s1'])==0 and D.count_all_writeups()==0)
check('draft hidden from staff list',len(D.get_writeups(user_id=ids['s1']))==0 and len(D.get_writeups())==0)
check('draft listed for managers',D.count_writeup_drafts()==1 and len(D.get_writeup_drafts())==1)
check('staff NOT notified',notes_for(ids['s1'])==[],notes_for(ids['s1']))
check('managers + admin notified',all(any('needs your review' in m for m in notes_for(ids[x])) for x in('mgr','mgr2','admin')))
check('threshold=1 but draft did NOT suspend',row("select active from users where id=?",ids['s1'])['active']==1)
# ---------- 3. confirm -> now it counts
uid,susp=D.confirm_writeup(w['id'],ids['mgr'])
w=row("select * from writeups where id=?",w['id'])
check('confirm marks issued, attributed to confirming manager',w['status']=='issued' and w['issued_by']==ids['mgr'] and w['reviewed_by']==ids['mgr'] and w['reviewed_at'])
check('confirm counts + suspends at threshold',susp and D.count_writeups(ids['s1'])==1 and row("select active from users where id=?",ids['s1'])['active']==0)
check('staff notified only after confirm',any('received a writeup' in m for m in notes_for(ids['s1'])))
check('second confirm is a no-op',D.confirm_writeup(w['id'],ids['mgr2'])==(None,False))
# ---------- 4. dismiss stays dismissed
shift('s2',yest);D.auto_draft_noshow_writeups()
wid=row("select id from writeups where user_id=? and status='draft'",ids['s2'])['id']
check('dismiss works',D.dismiss_writeup(wid,ids['mgr']) is True and D.count_writeups(ids['s2'])==0)
check('dismissed is NOT re-drafted',D.auto_draft_noshow_writeups()==[] and row("select count(*) n from writeups where user_id=?",ids['s2'])['n']==1)
check('dismiss on non-draft refused',D.dismiss_writeup(wid,ids['mgr']) is False)
ns=[x for x in D.get_no_shows(buffer_minutes=0) if x['shift']['user_id']==ids['s2']]
check('no-show page reports dismissed status',ns and ns[0]['writeup_status']=='dismissed' and ns[0]['already_flagged'])
# ---------- 5. lateness -> draft
D.update_writeup_settings(5,True,10,15)
shift('s3',today,'09:00','17:00')
late,wid=D.check_and_draft_lateness_writeup(ids['s3'],datetime.combine(today,datetime.min.time()).replace(hour=9,minute=30))
r=row("select * from writeups where id=?",wid)
check('lateness creates draft',late==30 and r and r['status']=='draft' and r['late_minutes']==30 and r['notes'].startswith('Auto-detected'),r and dict(r))
check('lateness not duplicated',D.check_and_draft_lateness_writeup(ids['s3'],datetime.combine(today,datetime.min.time()).replace(hour=9,minute=40))[1] is None)
check('lateness draft not counted / not visible',D.count_writeups(ids['s3'])==0 and not D.get_writeups(user_id=ids['s3']))
check('below-threshold lateness makes nothing',D.check_and_draft_lateness_writeup(ids['mgr'],datetime.now())==(0,None))
# ---------- 6. manager flags a no-show that already has a draft -> confirms it, no duplicate
shift('s3',yest);D.auto_draft_noshow_writeups()
before=row("select count(*) n from writeups where user_id=? and late_minutes=-1 and shift_date=?",ids['s3'],yest.isoformat())['n']
wid,susp=D.issue_no_show_writeup(ids['s3'],yest.isoformat(),ids['mgr2'])
after=row("select count(*) n from writeups where user_id=? and late_minutes=-1 and shift_date=?",ids['s3'],yest.isoformat())['n']
check('manual flag confirms existing draft (no duplicate)',before==after==1 and row("select status from writeups where id=?",wid)['status']=='issued')
check('manual flag twice is idempotent',D.issue_no_show_writeup(ids['s3'],yest.isoformat(),ids['mgr2'])[0]==wid and row("select count(*) n from writeups where user_id=? and late_minutes=-1 and shift_date=?",ids['s3'],yest.isoformat())['n']==1)
# ---------- 7. remove
D.delete_writeup(wid,adm)
check('removing an auto-detectable writeup hides it and stops it counting',row("select status from writeups where id=?",wid)['status']=='dismissed' and D.count_writeups(ids['s3'])==0 and not D.get_writeups(user_id=ids['s3']))
D.auto_draft_noshow_writeups()
check('removed writeup is NOT re-created by detection',row("select count(*) n from writeups where user_id=? and late_minutes=-1 and shift_date=?",ids['s3'],yest.isoformat())['n']==1)
mid,_=D.create_writeup(ids['s2'],ids['mgr'],'manual reason')
D.delete_writeup(mid,adm)
check('manual writeup is really deleted',row("select 1 from writeups where id=?",mid) is None)
check('admin cannot be written up',D.create_writeup(adm,ids['mgr'],'x')==(None,False) and D.create_writeup(adm,ids['mgr'],'x',status='draft')==(None,False))
# ---------- 8. HTTP flows
import app as A
A.app.config.update(TESTING=False,DEBUG=False,WTF_CSRF_ENABLED=False,PROPAGATE_EXCEPTIONS=False)
def login(u):
    c=A.app.test_client();r=c.post('/',data={'username':u,'password':'pass1234' if u!='admin' else 'admin123'});return c
for u in ('s1','s3'): con.execute("update users set active=1 where id=?",(ids[u],))
con.commit()
D.update_writeup_settings(9,True,10,15)
shift('s2',today-timedelta(days=2));D.auto_draft_noshow_writeups()
did=row("select id from writeups where user_id=? and status='draft'",ids['s2'])['id']
m=login('mgr');page=m.get('/writeups').get_data(as_text=True)
check('manager sees drafts panel + nav badge',('Drafts awaiting review' in page) and 'notif-badge' in page)
check('dashboard shows Writeup Drafts card',('Writeup Drafts Awaiting Review' in m.get('/dashboard').get_data(as_text=True)))
st=login('s2');mine=st.get('/writeups/mine').get_data(as_text=True)
check('staff page hides the draft',('No-show' not in mine) and 'no writeups on record' in mine.lower())
check('staff cannot confirm (not a manager)',st.post(f'/writeups/{did}/confirm').status_code in(302,403) and row("select status from writeups where id=?",did)['status']=='draft')
check('anonymous cannot confirm',A.app.test_client().post(f'/writeups/{did}/confirm').status_code in(302,401,403) and row("select status from writeups where id=?",did)['status']=='draft')
r=m.post(f'/writeups/{did}/confirm',data={'from_page':'no_shows'});check('confirm redirects back to whitelisted page',r.status_code==302 and r.headers['Location'].endswith('/no-shows'),r.headers.get('Location'))
check('after confirm staff sees it',('No-show' in st.get('/writeups/mine').get_data(as_text=True)))
r=m.post(f'/writeups/{did}/confirm',data={'from_page':'https://evil.example'});check('open-redirect value ignored',r.status_code==302 and 'evil' not in r.headers['Location'])
# self-review block: manager is the subject
shift('mgr',yest);D.auto_draft_noshow_writeups()
sd=row("select id from writeups where user_id=? and status='draft'",ids['mgr'])['id']
m.post(f'/writeups/{sd}/confirm');m.post(f'/writeups/{sd}/dismiss')
check('manager cannot review a draft about themselves',row("select status from writeups where id=?",sd)['status']=='draft')
check('self-draft: UI shows "another manager"',('Another manager must review' in m.get('/writeups').get_data(as_text=True)))
m2=login('mgr2');m2.post(f'/writeups/{sd}/dismiss')
check('another manager can review it',row("select status from writeups where id=?",sd)['status']=='dismissed')
# no-shows page renders draft state
shift('s1',today-timedelta(days=3));D.auto_draft_noshow_writeups()
ns=m.get('/no-shows?date='+today.isoformat()).get_data(as_text=True)
check('no-shows page shows draft + confirm button',('>Draft<' in ns) and '/confirm' in ns)
# every GET page still renders
bad=[]
for rule in A.app.url_map.iter_rules():
    if 'GET' in rule.methods and not rule.arguments and rule.endpoint not in('static','logout'):
        try:
            code=m.get(rule.rule).status_code
            if code>=500: bad.append((rule.rule,code))
        except Exception as e: bad.append((rule.rule,type(e).__name__))
check('all manager GET pages render without 500',not bad,bad)
print(f"\n{n[0]-len(fails)}/{n[0]} passed");
if fails: print("FAILED:",*fails,sep="\n  ");sys.exit(1)
