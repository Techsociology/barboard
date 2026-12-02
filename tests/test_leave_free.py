# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,logging
from datetime import date,datetime,timedelta
d=sys.argv[1];os.chdir(d);sys.path.insert(0,d)
tmp=tempfile.mkdtemp();dbp=os.path.join(tmp,'t.db');os.environ['BARBOARD_DB']=dbp
logging.disable(logging.CRITICAL)
fails=[];n=[0]
def check(name,cond,extra=''):
    n[0]+=1
    if not cond: fails.append(f"{name} {extra}")
    print(('PASS ' if cond else 'FAIL ')+name+(' '+str(extra) if (extra and not cond) else ''))
# ---- migration from the pre-feature schema (old.db has no original_user_id)
import shutil,database as D
if os.path.exists('/tmp/old.db'):
    mig=os.path.join(tmp,'m.db');shutil.copy('/tmp/old.db',mig);D.DB_PATH=mig;D.init_db()
    cols=[r[1] for r in sqlite3.connect(mig).execute("pragma table_info(shifts)")]
    check('migration adds shifts.original_user_id',"original_user_id" in cols,cols)
D.DB_PATH=dbp;D.init_db();D.create_first_admin('admin','admin123','Administrator')
for u,r in [('mgr','manager'),('a','staff'),('b','staff'),('c','staff')]:
    D.create_user(u,'pass1234',u.upper(),r,email=f'{u}@x.com',phone='5',pin='1111',hourly_rate=10.0)
con=sqlite3.connect(dbp);con.row_factory=sqlite3.Row
ids={r['username']:r['id'] for r in con.execute("select id,username from users")};adm=ids['admin']
today=date.today();yest=today-timedelta(days=1);tmr=today+timedelta(days=1);d3=today+timedelta(days=3);d9=today+timedelta(days=9)
def shift(u,day,st='17:00',en='23:00'):
    return D.create_shift(ids[u] if u else None,D.get_week_start(day).isoformat(),day.isoformat(),st,en,'Bartender','keep me' if u=='a' and day==tmr else '',adm)
def sh(i): return con.execute("select * from shifts where id=?",(i,)).fetchone()
def notes_for(u): return [r['message'] for r in con.execute("select message from notifications where user_id=?",(ids[u],))]
def drafts(): return sorted(r['username'] for r in con.execute("select u.username from writeups w join users u on u.id=w.user_id where w.status='draft'"))
s_past=shift('a',yest);s_tmr=shift('a',tmr);s_d3=shift('a',d3);s_out=shift('a',d9);s_b=shift('b',tmr)
# a pending swap involving a's shift tomorrow
D.create_swap_request(ids['a'],ids['c'],s_tmr,None,'x');sw=con.execute("select id from swap_requests").fetchone()['id']
fair_before=con.execute("select count(*) n from shift_fair_tracking where shift_id=?",(s_tmr,)).fetchone()['n']
# a pending leave must change nothing
rid=D.create_leave_request(ids['a'],'vacation',yest.isoformat(),d3.isoformat(),'trip')
D.auto_draft_noshow_writeups()
check('PENDING leave frees nothing',sh(s_tmr)['user_id']==ids['a'])
check('PENDING leave does not exempt a past no-show',drafts()==['a'],drafts())
con.execute("delete from writeups");con.commit()
# ---- approve
freed=D.review_leave_request(rid,'approved',ids['mgr'])
check('approval returns count of freed shifts',freed==2,freed)
check('future shifts in range are unassigned',sh(s_tmr)['user_id'] is None and sh(s_d3)['user_id'] is None)
check('original owner remembered',sh(s_tmr)['original_user_id']==ids['a'] and sh(s_d3)['original_user_id']==ids['a'])
check('past shift left alone',sh(s_past)['user_id']==ids['a'] and sh(s_past)['original_user_id'] is None)
check('shift outside range left alone',sh(s_out)['user_id']==ids['a'])
check("other people's shifts untouched",sh(s_b)['user_id']==ids['b'])
check('existing note kept, reason appended',sh(s_tmr)['notes'].startswith('keep me') and 'Uncovered: A is on approved time off' in sh(s_tmr)['notes'],sh(s_tmr)['notes'])
check('fair-tracking rows for freed shifts removed',con.execute("select count(*) n from shift_fair_tracking where shift_id in (?,?)",(s_tmr,s_d3)).fetchone()['n']==0)
check('pending swap on a freed shift closed',con.execute("select status from swap_requests where id=?",(sw,)).fetchone()['status']=='rejected')
check('both swap parties told',any('swap request was cancelled' in m for m in notes_for('a')) and any('swap request was cancelled' in m for m in notes_for('c')))
check('managers + admin told to find cover',all(any('need cover' in m for m in notes_for(x)) for x in('mgr','admin')))
check('requester not told "needs cover"',not any('need cover' in m for m in notes_for('a')))
check('employee told request approved',any('approved' in m for m in notes_for('a')))
# ---- no-show interplay
D.auto_draft_noshow_writeups()
check('past shift covered by approved leave: NO no-show draft',drafts()==[],drafts())
check('unassigned shifts never produce no-shows',all(x['shift']['id'] not in (s_tmr,s_d3) for x in D.get_no_shows(buffer_minutes=0)))
# ---- guards
check('approving twice is refused (no double release)',D.review_leave_request(rid,'approved',ids['mgr']) is None)
check('re-rejecting an approved request is refused',D.review_leave_request(rid,'rejected',ids['mgr']) is None and con.execute("select status from leave_requests where id=?",(rid,)).fetchone()['status']=='approved')
check('invalid status refused',D.review_leave_request(rid,'banana',ids['mgr']) is None)
check('unknown request refused',D.review_leave_request(9999,'approved',ids['mgr']) is None)
check('no duplicate manager notifications',sum('need cover' in m for m in notes_for('mgr'))==1)
# ---- rejected leave: nothing freed, no exemption
s2=shift('c',tmr);s2p=shift('c',yest)
rid2=D.create_leave_request(ids['c'],'sick',yest.isoformat(),tmr.isoformat(),'ill')
check('rejection returns 0 and frees nothing',D.review_leave_request(rid2,'rejected',ids['mgr'])==0 and sh(s2)['user_id']==ids['c'])
D.auto_draft_noshow_writeups()
check('REJECTED leave does not exempt a no-show',drafts()==['c'],drafts())
# ---- retroactive approval after a draft exists: draft stays for a manager to dismiss (human in the loop)
rid3=D.create_leave_request(ids['c'],'sick',yest.isoformat(),yest.isoformat(),'was ill')
D.review_leave_request(rid3,'approved',ids['mgr'])
check('retroactive approval keeps existing draft (manager dismisses)',drafts()==['c'])
# ---- a shift that has already started today is not freed
now=datetime.now()
if now.hour>=1:
    started=shift('b',today,'00:00','00:30')
    rid4=D.create_leave_request(ids['b'],'personal',today.isoformat(),today.isoformat(),'x');D.review_leave_request(rid4,'approved',ids['mgr'])
    check('already-started shift today is NOT freed',sh(started)['user_id']==ids['b'])
# ---- HTTP: schedule shows it, approve flow flashes
import app as A
A.app.config.update(TESTING=False,DEBUG=False,WTF_CSRF_ENABLED=False,PROPAGATE_EXCEPTIONS=False)
c=A.app.test_client();c.post('/',data={'username':'mgr','password':'pass1234'})
rid5=D.create_leave_request(ids['b'],'vacation',d9.isoformat(),d9.isoformat(),'later');shift('b',d9)
r=c.post(f'/time-off/{rid5}/review',data={'status':'approved'},follow_redirects=True);t=r.get_data(as_text=True)
check('approve route flashes uncovered-shift warning',('now unassigned and need cover' in t),r.status_code)
r=c.post(f'/time-off/{rid5}/review',data={'status':'rejected'},follow_redirects=True)
check('second review shows "already reviewed"',('already reviewed' in r.get_data(as_text=True)))
wk=D.get_week_start(d9).isoformat()
page=c.get(f'/schedule?month={d9.strftime("%Y-%m")}').get_data(as_text=True)   # // schedule is a month view; ask for the shift's month //
check('schedule page shows the open shift',('Unassigned' in page) and 'Uncovered' in page,len(page))
bad=[(u.rule,c.get(u.rule).status_code) for u in A.app.url_map.iter_rules() if 'GET' in u.methods and not u.arguments and u.endpoint not in('static','logout') and c.get(u.rule).status_code>=500]
check('all pages still render',not bad,bad)
print(f"\n{n[0]-len(fails)}/{n[0]} passed")
if fails: print("FAILED:",*fails,sep="\n  ");sys.exit(1)
