# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3
from datetime import date,timedelta
root=sys.argv[1]; os.chdir(root); sys.path.insert(0,root)
os.environ['BARBOARD_DB']=os.path.join(tempfile.mkdtemp(),'o.db')
import database as D, app as A
A.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,SESSION_COOKIE_SECURE=False)
fails=[];n=[0]
def ck(l,c,x=''):
    n[0]+=1; print(('PASS ' if c else 'FAIL ')+l+(' '+str(x)[:300] if not c else ''))
    if not c: fails.append(l)
def fresh():
    D.DB_PATH=os.path.join(tempfile.mkdtemp(),'x.db'); D.init_db()
    D.create_first_admin('admin','admin123','Admin')
    for u,r in (('mgr','manager'),('amy','staff'),('bob','staff'),('cat','staff')):
        D.create_user(u,'pw12345',u.title(),r)
    c=sqlite3.connect(D.DB_PATH); c.row_factory=sqlite3.Row; return c
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def day(n): return (date.today()+timedelta(days=n)).isoformat()
def mk(d=3,s='18:00',e='23:00',role='Opener',uidv=None,notes=''):
    return D.create_shift(uidv,D.get_week_start(date.fromisoformat(day(d))).isoformat(),day(d),s,e,role,notes,uid('admin'))
def cl(sid):
    with D.get_conn() as c: return [dict(r) for r in c.execute("select * from shift_claims where shift_id=?",(sid,))]
def who(sid): return D.get_shift_by_id(sid)['user_id']
def client(u):
    t=A.app.test_client()
    with t.session_transaction() as s: s['user_id']=uid(u)
    return t
def post(t,url):
    try: return t.post(url).status_code
    except Exception as ex: return 'EXC'
def get(t,url):
    return t.get(url)
def notes_for(u): return [x['message'] for x in D.get_notifications(uid(u))]

fresh()
# basic claim / approve
s=mk(); ck('shift is open',D.get_open_shifts() and who(s) is None)
cid,why=D.create_shift_claim(s,uid('amy')); ck('claim ok',cid and not why,why)
ck('manager notified',any('Amy' in m for m in notes_for('mgr')) and any('Amy' in m for m in notes_for('admin')))
ck('duplicate blocked',D.create_shift_claim(s,uid('amy'))[1] is not None)
cid2,_=D.create_shift_claim(s,uid('bob'))
ok,msg=D.approve_shift_claim(cid,uid('mgr')); ck('approve ok',ok,msg)
ck('shift assigned to amy',who(s)==uid('amy'))
st={c['user_id']:c['status'] for c in cl(s)}; ck('amy approved, bob closed',st[uid('amy')]=='approved' and st[uid('bob')]=='closed',st)
ck('bob told',any('someone else' in m for m in notes_for('bob')))
ck('amy told',any('approved' in m for m in notes_for('amy')))
ck('no longer open',not any(x['id']==s for x in D.get_open_shifts()))
ck('re-approve refused',D.approve_shift_claim(cid,uid('mgr'))[0] is False)
ck('claim on filled refused',D.create_shift_claim(s,uid('cat'))[1] is not None)

# reject / re-claim / withdraw
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy'))
ck('reject',D.reject_shift_claim(cid,uid('mgr')) and who(s) is None)
ck('amy told of decline',any('not approved' in m for m in notes_for('amy')))
ck('no re-claim after decline',D.create_shift_claim(s,uid('amy'))[1] is not None)
ck('other can still claim',D.create_shift_claim(s,uid('bob'))[0] is not None)
cb=[c for c in cl(s) if c['user_id']==uid('bob')][0]['id']
ck('other user cannot withdraw',D.withdraw_shift_claim(cb,uid('cat')) is False)
ck('withdraw own',D.withdraw_shift_claim(cb,uid('bob')) is True)
ck('claim again after withdraw',D.create_shift_claim(s,uid('bob'))[0] is not None)

# eligibility
fresh()
s=mk(role='Bartender'); ck('cert required',D.create_shift_claim(s,uid('amy'))[1] and 'certification' in D.create_shift_claim(s,uid('amy'))[1])
D.set_user_certs(uid('amy'),['Bartender']); ck('cert ok',D.create_shift_claim(s,uid('amy'))[0] is not None)
s2=mk(d=5); D.create_leave_request(uid('bob'),'vacation',day(4),day(6),'x')
with D.get_conn() as c: c.execute("update leave_requests set status='approved'"); c.commit()
ck('leave blocks','time off' in (D.create_shift_claim(s2,uid('bob'))[1] or ''))
s3=mk(d=7,s='10:00',e='16:00',uidv=uid('cat')); s4=mk(d=7,s='15:00',e='20:00')
ck('overlap blocks','already have a shift' in (D.create_shift_claim(s4,uid('cat'))[1] or ''))
past=mk(d=-1); ck('past blocked',D.create_shift_claim(past,uid('amy'))[1] is not None)
ck('past not listed',not any(x['id']==past for x in D.get_open_shifts()))
with D.get_conn() as c: c.execute("update users set active=0 where username='cat'"); c.commit()
s5=mk(d=9); ck('inactive blocked',D.create_shift_claim(s5,uid('cat'))[1] is not None)

# approve re-validates
fresh(); s=mk(d=4); cid,_=D.create_shift_claim(s,uid('amy'))
D.create_leave_request(uid('amy'),'vacation',day(3),day(5),'x')
with D.get_conn() as c: c.execute("update leave_requests set status='approved'"); c.commit()
ok,msg=D.approve_shift_claim(cid,uid('mgr')); ck('approval refused after leave appears',not ok and who(s) is None,msg)

# race: shift got assigned between check and update
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy'))
orig=D.claim_blocker
def sneaky(u,sh):
    r=orig(u,sh)
    with D.get_conn() as c: c.execute("update shifts set user_id=? where id=?",(uid('bob'),sh['id'])); c.commit()
    return r
D.claim_blocker=sneaky
ok,msg=D.approve_shift_claim(cid,uid('mgr')); D.claim_blocker=orig
ck('race: conditional update protects',not ok and who(s)==uid('bob'),msg)

# manager direct assignment resolves claims; uncovered note stripped
fresh(); s=mk(notes='Uncovered: Dan is on approved time off · bring ID'); cid,_=D.create_shift_claim(s,uid('amy')); D.create_shift_claim(s,uid('bob'))
sh=D.get_shift_by_id(s)
D.update_shift(s,uid('bob'),sh['day_date'],sh['start_time'],sh['end_time'],sh['role_label'],sh['notes'])
st={c['user_id']:c['status'] for c in cl(s)}; ck('direct assign: bob approved, amy closed',st[uid('bob')]=='approved' and st[uid('amy')]=='closed',st)
fresh(); s=mk(notes='Uncovered: Dan is on approved time off · bring ID'); cid,_=D.create_shift_claim(s,uid('amy')); D.approve_shift_claim(cid,uid('mgr'))
ck('approval strips Uncovered, keeps other note',D.get_shift_by_id(s)['notes']=='bring ID',D.get_shift_by_id(s)['notes'])
ck('strip helper',D.strip_uncovered_note('Uncovered: x')=='' and D.strip_uncovered_note(None)=='')
ck('fair tracking written',sqlite3.connect(D.DB_PATH).execute("select count(*) from shift_fair_tracking where shift_id=?",(s,)).fetchone()[0]==1)

# routes / permissions / badges / privacy
fresh(); s=mk(notes='Uncovered: Dan is on approved time off · bring ID'); mk(d=6)
amy,mgr=client('amy'),client('mgr')
r=get(amy,'/open-shifts'); ck('staff page 200',r.status_code==200)
h=r.get_data(as_text=True); ck('staff does not see Uncovered note',('Uncovered' not in h) and 'bring ID' in h)
ck('staff does not see review table','Claims Awaiting Review' not in h)
ck('staff badge counts claimable',D.count_claimable_open_shifts(uid('amy'))==2)
ck('claim via route',post(amy,f'/open-shifts/{s}/claim') in (302,)); 
ck('claim recorded',len(cl(s))==1); cid=cl(s)[0]['id']
ck('badge drops by pending',D.count_claimable_open_shifts(uid('amy'))==1)
ck('staff cannot approve',post(amy,f'/open-shifts/claims/{cid}/approve') in (302,403,'EXC') and who(s) is None)
ck('staff cannot reject',post(amy,f'/open-shifts/claims/{cid}/reject') in (302,403,'EXC') and cl(s)[0]['status']=='pending')
ck('manager sees review table + note',(lambda t:'Claims Awaiting Review' in t and 'Uncovered' in t)(get(mgr,'/open-shifts').get_data(as_text=True)))
ck('manager badge = pending count',D.count_pending_claims()==1)
ck('dashboard panel',('Shift Claims Awaiting Review' in get(mgr,'/').get_data(as_text=True)) or ('Shift Claims Awaiting Review' in get(mgr,'/dashboard').get_data(as_text=True)))
ck('approve via route',post(mgr,f'/open-shifts/claims/{cid}/approve')==302 and who(s)==uid('amy'))
ck('manager count 0 after',D.count_pending_claims()==0)
ck('withdraw by other staff fails via route',post(client('bob'),f'/open-shifts/claims/{cid}/withdraw')==302 and cl(s)[0]['status']=='approved')
ck('anon redirected',A.app.test_client().get('/open-shifts').status_code in (302,401))

# reconsider
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy')); D.reject_shift_claim(cid,uid('mgr'))
ck('declined list shows it',[c['id'] for c in D.get_declined_claims()]==[cid] and D.get_declined_claims()[0]['role_label']=='Opener')
ck('cannot reconsider a pending claim',D.reconsider_shift_claim(D.create_shift_claim(s,uid('bob'))[0],uid('mgr'))[0] is False)
ok,msg=D.reconsider_shift_claim(cid,uid('mgr')); ck('reconsider ok',ok,msg)
ck('back to pending, review fields cleared',[(c['status'],c['reviewed_by']) for c in cl(s) if c['id']==cid]==[('pending',None)])
ck('amy notified',any('reconsidering' in m for m in notes_for('amy')))
ck('not listed as declined any more',D.get_declined_claims()==[])
ck('double reconsider refused',D.reconsider_shift_claim(cid,uid('mgr'))[0] is False)
ok,_=D.approve_shift_claim(cid,uid('mgr')); ck('reconsidered claim can be approved',ok and who(s)==uid('amy'))
fresh(); s=mk(d=4); cid,_=D.create_shift_claim(s,uid('amy')); D.reject_shift_claim(cid,uid('mgr'))
D.create_leave_request(uid('amy'),'vacation',day(3),day(5),'x')
with D.get_conn() as c: c.execute("update leave_requests set status='approved'"); c.commit()
ok,msg=D.reconsider_shift_claim(cid,uid('mgr')); ck('reconsider re-validates (leave)',not ok and cl(s)[0]['status']=='rejected',msg)
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy')); D.reject_shift_claim(cid,uid('mgr')); D.update_shift(s,uid('bob'),day(3),'18:00','23:00','Opener','')
ck('reconsider refused once shift is filled',D.reconsider_shift_claim(cid,uid('mgr'))[0] is False and D.get_declined_claims()==[])
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy')); D.reject_shift_claim(cid,uid('mgr'))
amy,mgr=client('amy'),client('mgr')
ck('staff cannot reconsider',post(amy,f'/open-shifts/claims/{cid}/reconsider') in (302,403,'EXC') and cl(s)[0]['status']=='rejected')
ck('staff sees no declined panel','Declined Claims' not in get(amy,'/open-shifts').get_data(as_text=True))
ck('manager sees declined panel','Declined Claims' in get(mgr,'/open-shifts').get_data(as_text=True))
ck('manager reconsiders via route',post(mgr,f'/open-shifts/claims/{cid}/reconsider')==302 and cl(s)[0]['status']=='pending')
fresh(); s=mk(); cid,_=D.create_shift_claim(s,uid('amy')); D.reject_shift_claim(cid,uid('mgr'))
orig=D.claim_blocker
def sneaky2(u,sh):
    r=orig(u,sh)
    with D.get_conn() as c: c.execute("update shift_claims set status='withdrawn' where id=?",(cid,)); c.commit()
    return r
D.claim_blocker=sneaky2; ok,msg=D.reconsider_shift_claim(cid,uid('mgr')); D.claim_blocker=orig
ck('reconsider race: conditional update protects',not ok and cl(s)[0]['status']=='withdrawn',msg)

# leave warning when scheduling
fresh(); mgr=client('mgr')
D.create_leave_request(uid('amy'),'vacation',day(10),day(12),'x')
rid=sqlite3.connect(D.DB_PATH).execute("select id from leave_requests").fetchone()[0]
def flashes(t):
    with t.session_transaction() as s: return [m for _,m in s.get('_flashes',[])]
def addshift(t,u,d):
    with t.session_transaction() as ss: ss.pop('_flashes',None)
    r=t.post('/schedule/add',data=dict(user_id=uid(u),day_date=day(d),start_time='18:00',end_time='23:00',role_label='Opener',notes=''))
    return r.status_code,flashes(t)
st,fl=addshift(mgr,'amy',11); ck('pending leave: no warning',not any('time off' in m for m in fl),fl)
with D.get_conn() as c: c.execute("update leave_requests set status='approved'"); c.commit()
st,fl=addshift(mgr,'amy',11); ck('approved leave: warning on add, shift still saved',st==302 and any('Approved time off' in m for m in fl),fl)
sid=[r['id'] for r in D.get_open_shifts()] ; 
with D.get_conn() as c: cnt=c.execute("select count(*) from shifts where user_id=?",(uid("amy"),)).fetchone()[0]
ck("shift was saved despite warning",cnt>=2,cnt)
st,fl=addshift(mgr,'amy',13); ck('day after leave: no warning',not any('time off' in m for m in fl),fl)
st,fl=addshift(mgr,'bob',11); ck('other person: no warning',not any('time off' in m for m in fl),fl)
st,fl=addshift(mgr,'amy',12); ck('last leave day: warning',any('Approved time off' in m for m in fl),fl)
with D.get_conn() as c: eid=c.execute("select id from shifts where day_date=? and user_id=?",(day(13),uid('amy'))).fetchone()[0]
mgr.post(f'/schedule/edit/{eid}',data=dict(user_id=uid('amy'),day_date=day(10),start_time='18:00',end_time='23:00',role_label='Opener',notes=''))
ck('warning on edit too',any('Approved time off' in m for m in flashes(mgr)),flashes(mgr))
ck('leave map has it',D.get_approved_leave_map()[uid('amy')]==[[day(10),day(12)]])
h=mgr.get('/schedule/add').get_data(as_text=True); ck('form carries leave data',f'"{uid("amy")}"' in h and day(10) in h and '🏖' in h)
ck('old DB without table upgrades',(lambda: (sqlite3.connect(D.DB_PATH).execute('drop table shift_claims'),D.init_db(),True)[-1])())
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
