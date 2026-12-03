# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,logging,json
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
    for u,r in (('mgr','manager'),('amy','staff'),('bob','staff')): D.create_user(u,'pw12345',u.title(),r)
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def client(u):
    t=A.app.test_client()
    with t.session_transaction() as s: s['user_id']=uid(u)
    return t
def day(k): return (date.today()+timedelta(days=k)).isoformat()
def mkrec(u,k,start='18:00',end='23:00',fmt=' '):
    ci=f'{day(k)}{fmt}{start}:00'; co=f'{day(k)}{fmt}{end}:00' if end else None
    with D.get_conn() as c:
        c.execute("insert into time_records (user_id,clock_in,clock_out) values (?,?,?)",(uid(u),ci,co)); c.commit()
        return c.execute("select max(id) from time_records").fetchone()[0]
def rec(i):
    with D.get_conn() as c:
        r=c.execute("select * from time_records where id=?",(i,)).fetchone(); return dict(r) if r else None
def log(action=None):
    with D.get_conn() as c: rows=[dict(r) for r in c.execute("select * from audit_log order by id")]
    return [r for r in rows if action is None or r['action']==action]
def form(k,**o): return {**dict(clock_in=f'{day(k)}T18:00',clock_out=f'{day(k)}T23:00',break_mins='0',notes=''),**o}

# ================= migration + default =================
d=tempfile.mkdtemp(); old=os.path.join(d,'old.db'); c=sqlite3.connect(old)
c.executescript("""CREATE TABLE payroll_settings (id INTEGER PRIMARY KEY DEFAULT 1, weekly_ot_hours REAL NOT NULL DEFAULT 40,
 daily_ot_hours REAL NOT NULL DEFAULT 0, ot_multiplier REAL NOT NULL DEFAULT 1.5); INSERT INTO payroll_settings (id, weekly_ot_hours) VALUES (1, 44);"""); c.commit(); c.close()
D.DB_PATH=old; D.init_db()
cols={r[1] for r in sqlite3.connect(old).execute("pragma table_info(payroll_settings)")}
ck('existing database gets the locked_through column',('locked_through' in cols))
ck('...and keeps its overtime rule',D.get_payroll_rules()['weekly_ot_hours']==44.0 and D.get_locked_through() is None)
D.init_db(); ck('running init_db again is harmless',D.get_locked_through() is None)
fresh(); ck('new database starts unlocked',D.get_locked_through() is None and not D.is_date_locked(day(-100)))

# ================= set_locked_through rules =================
fresh()
ck('invalid date refused',D.set_locked_through('garbage')[0] is False and D.get_locked_through() is None)
ck('today refused',D.set_locked_through(day(0))[0] is False)
ck('future refused',D.set_locked_through(day(5))[0] is False)
ok,msg=D.set_locked_through(day(-1)); ck('yesterday allowed',ok and D.get_locked_through()==day(-1),msg)
ck('can move it back',D.set_locked_through(day(-8))[0] and D.get_locked_through()==day(-8))
ck('empty value unlocks everything',D.set_locked_through('')[0] and D.get_locked_through() is None)
ck('None unlocks too',D.set_locked_through(day(-3))[0] and D.set_locked_through(None)[0] and D.get_locked_through() is None)
op=mkrec('amy',-6,end=None)
ok,msg=D.set_locked_through(day(-5)); ck('cannot lock while someone is still clocked in from that period',not ok and 'Amy' in msg and D.get_locked_through() is None,msg)
ck('...but an open record after the lock day is fine',D.set_locked_through(day(-7))[0])
ck('lock never touches open-record check when unlocking',D.set_locked_through('')[0])

# ================= database-level guards =================
fresh(); old_r=mkrec('amy',-10); edge=mkrec('amy',-5); after=mkrec('amy',-4); night=mkrec('bob',-5,'22:00','06:00'); tfmt=mkrec('bob',-9,fmt='T')
D.set_locked_through(day(-5))
ck('is_date_locked: before / on / after',D.is_date_locked(day(-10)) and D.is_date_locked(day(-5)) and not D.is_date_locked(day(-4)))
ck('is_date_locked understands the form format (T)',D.is_date_locked(f'{day(-6)}T10:00') and not D.is_date_locked(f'{day(-3)}T10:00'))
ck('edit of a locked record refused',D.edit_time_record(old_r,f'{day(-10)} 17:00:00',f'{day(-10)} 23:00:00',0,'x',1) is False and rec(old_r)['notes'] in (None,''))
ck('edit on the lock day itself refused',D.edit_time_record(edge,f'{day(-5)} 17:00:00',f'{day(-5)} 23:00:00',0,'x',1) is False)
ck('night shift counts on its clock-in day (locked)',D.edit_time_record(night,f'{day(-5)} 22:00:00',f'{day(-4)} 07:00:00',0,'x',1) is False and rec(night)['clock_out'].endswith('06:00:00'))
ck("'T'-format record is locked too",D.edit_time_record(tfmt,f'{day(-9)}T10:00:00',None,0,'x',1) is False)
ck('delete of a locked record refused',D.delete_time_record(old_r) is False and rec(old_r) is not None)
ck('delete of the lock-day record refused',D.delete_time_record(edge) is False and rec(edge) is not None)
ck('record after the lock edits normally',D.edit_time_record(after,f'{day(-4)} 17:00:00',f'{day(-4)} 23:30:00',5,'ok',1) is True and rec(after)['notes']=='ok')
ck('cannot move an editable record INTO the locked period',D.edit_time_record(after,f'{day(-6)} 18:00:00',f'{day(-6)} 23:00:00',0,'',1) is False and rec(after)['clock_in'].startswith(day(-4)))
ck('garbage start time is refused, not stored',D.edit_time_record(after,'not-a-date',None,0,'',1) is False and rec(after)['clock_in'].startswith(day(-4)))
ck('record after the lock deletes normally',D.delete_time_record(after) is True and rec(after) is None)
ci=D.clock_in(uid('amy')); ck('clocking in today works while locked',ci is not None)
D.clock_out(ci,0,''); ck('clocking out works while locked',rec(ci)['clock_out'] is not None)
D.set_locked_through(''); ck('after unlocking, old records edit again',D.edit_time_record(old_r,f'{day(-10)} 17:00:00',f'{day(-10)} 23:00:00',0,'fixed',1) is True and rec(old_r)['notes']=='fixed')
ck('...and delete again',D.delete_time_record(old_r) is True)

# ================= deleting an account would cascade =================
fresh(); mkrec('amy',-10); mkrec('bob',-2); D.set_locked_through(day(-5)); AMY=uid('amy')
ck('has_locked_records: amy yes, bob no',D.user_has_locked_records(uid('amy')) and not D.user_has_locked_records(uid('bob')))
ck('db.delete_user refuses a user with locked records',D.delete_user(uid('amy')) is False and D.get_user_by_id(uid('amy')) is not None)
with D.get_conn() as c: n_rec=c.execute("select count(*) from time_records where user_id=?",(uid('amy'),)).fetchone()[0]
ck('their paid record is still there',n_rec==1)
ck('user with no locked records can be deleted',D.delete_user(uid('bob')) is True)
adm=client('admin'); adm.post(f'/users/{uid("amy")}/delete')
ck('route: delete refused, account intact',D.get_user_by_id(uid('amy')) is not None)
e=log('payroll.blocked'); ck('route: attempt recorded in the audit log',len(e)>=1 and 'delete' in e[-1]['summary'] and 'Amy' in e[-1]['summary'],e)
adm.post(f'/users/{uid("amy")}/deactivate'); ck('deactivating is still allowed',D.get_user_by_id(uid('amy'))['active']==0)
D.set_locked_through(''); adm.post(f'/users/{AMY}/delete'); ck('after unlock the account can be deleted',D.get_user_by_id(AMY) is None)

# ================= routes: time records =================
fresh(); adm=client('admin'); mgr=client('mgr'); lr=mkrec('amy',-10); ur=mkrec('amy',-2); D.set_locked_through(day(-5))
r=mgr.get(f'/timeclock/edit/{lr}'); ck('edit page for a locked record redirects away',r.status_code==302)
ck('...and records the attempt',any('edit' in x['summary'] and 'locked through' in x['summary'] for x in log('payroll.blocked')))
n0=len(log('payroll.blocked')); mgr.post(f'/timeclock/edit/{lr}',data=form(-10,notes='sneaky'))
ck('POST edit on a locked record changes nothing',rec(lr)['notes'] in (None,'') and len(log('payroll.blocked'))==n0+1)
ck('...and nothing is logged as a real edit',log('time_record.edit')==[])
adm.post(f'/timeclock/delete/{lr}'); ck('delete route: locked record survives',rec(lr) is not None)
ck('...attempt recorded as blocked delete',any('delete' in x['summary'] for x in log('payroll.blocked')))
ck('delete audit entry not written for a refused delete',log('time_record.delete')==[])
mgr.post(f'/timeclock/edit/{ur}',data=form(-2,notes='fine')); ck('unlocked record edits through the route',rec(ur)['notes']=='fine' and len(log('time_record.edit'))==1)
mgr.post(f'/timeclock/edit/{ur}',data=form(-8)); ck('moving a record into the locked period is refused',rec(ur)['clock_in'].startswith(day(-2)))
mgr.post(f'/timeclock/edit/{ur}',data=form(-2,clock_in='garbage')); ck('garbage start time does not crash or save',rec(ur)['clock_in'].startswith(day(-2)))
adm.post(f'/timeclock/delete/{ur}'); ck('unlocked record deletes through the route',rec(ur) is None and len(log('time_record.delete'))==1)
h=adm.get(f'/timeclock/admin?start_date={day(-12)}&end_date={day(0)}').get_data(as_text=True)
ck('time clock page: banner shows the lock',f'Payroll locked through {day(-5)}' in h)
ck('time clock page: locked row has no Edit/Del',h.count('🔒 locked')==1 and f'/timeclock/edit/{lr}' not in h and f'/timeclock/delete/{lr}' not in h)
ur2=mkrec('amy',-1); h=adm.get(f'/timeclock/admin?start_date={day(-12)}&end_date={day(0)}').get_data(as_text=True)
ck('time clock page: unlocked row keeps Edit',f'/timeclock/edit/{ur2}' in h)

# ================= routes: settings =================
fresh(); adm=client('admin'); mgr=client('mgr')
r=mgr.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-3)))
ck('manager cannot lock',D.get_locked_through() is None and r.status_code in (302,403))
adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-8)))
e=log('payroll.lock'); ck('admin locks; audit entry with before/after',D.get_locked_through()==day(-8) and len(e)==1 and f'through {day(-8)}' in e[0]['summary'] and json.loads(e[0]['details'])['changes']['locked_through']==['',day(-8)],e)
adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-8))); ck('locking the same day again logs nothing',len(log('payroll.lock'))==1 and len(log('payroll.unlock'))==0)
adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-2)))
ck('moving the lock forward logs a lock with "was"',len(log('payroll.lock'))==2 and f'was {day(-8)}' in log('payroll.lock')[-1]['summary'])
adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-9)))
e=log('payroll.unlock'); ck('moving the lock back logs an unlock',D.get_locked_through()==day(-9) and len(e)==1 and 'Moved the payroll lock back' in e[0]['summary'],e)
for bad,why in ((day(0),'today'),(day(3),'future'),('nonsense','garbage'),('','empty')):
    n0=len(log()); adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=bad))
    ck(f'lock with {why} date refused, nothing logged',D.get_locked_through()==day(-9) and len(log())==n0)
mkrec('bob',-12,end=None); n0=len(log()); adm.post('/settings/save',data=dict(section='payroll_lock',action='lock',locked_through=day(-3)))
ck('refused while an open record is in the period, nothing logged',D.get_locked_through()==day(-9) and len(log())==n0)
adm.post('/settings/save',data=dict(section='payroll_lock',action='unlock')); e=log('payroll.unlock')
ck('unlock everything logged',D.get_locked_through() is None and len(e)==2 and 'Unlocked payroll' in e[-1]['summary'])
n0=len(log()); adm.post('/settings/save',data=dict(section='payroll_lock',action='unlock')); ck('unlocking when already unlocked logs nothing',len(log())==n0)
h=adm.get('/settings').get_data(as_text=True)
ck('settings page shows the unlocked state and a date picker','Nothing is locked right now' in h and 'name="locked_through"' in h and 'Unlock everything' not in h)
with D.get_conn() as c: c.execute('update time_records set clock_out=clock_in where clock_out is null'); c.commit()
D.set_locked_through(day(-8)); h=adm.get('/settings').get_data(as_text=True)
ck('settings page shows lock + unlock button',f'Locked through {day(-8)}' in h and 'Unlock everything' in h)
import re; sug=re.search(r'name="locked_through"[^>]*value="([\d-]+)"',h).group(1); sd=date.fromisoformat(sug)
ck('suggested date is a past Sunday (end of a Mon-Sun week), not before the current lock',sd.weekday()==6 and sd<date.today() and sug>=day(-8),sug)
# ================= viewer & other pages =================
D.log_audit(1,'A','user.edit','decoy not about payroll')
h=adm.get('/audit-log?category=payroll').get_data(as_text=True)
ck('audit viewer: Payroll lock area filter lists lock entries only','Locked payroll through' in h and 'decoy not about payroll' not in h)
ck('audit viewer: area appears in the drop-down','value="payroll"' in adm.get('/audit-log').get_data(as_text=True))
ck('dashboard, time clock and hours pages still load while locked',all(adm.get(u).status_code==200 for u in ('/dashboard','/timeclock','/timeclock/admin')) )
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
