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
    for u,r in (('mgr','manager'),('amy','staff'),('bob','staff'),('cat','staff')): D.create_user(u,'pw12345',u.title(),r)
def uid(u):
    with D.get_conn() as c: return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def client(u):
    t=A.app.test_client()
    with t.session_transaction() as s: s['user_id']=uid(u)
    return t
def log(action=None):
    with D.get_conn() as c:
        rows=[dict(r) for r in c.execute("select * from audit_log order by id")]
    return [r for r in rows if action is None or r['action']==action]
def last(action):
    r=log(action); return r[-1] if r else None
def det(r): return json.loads(r['details']) if r and r['details'] else None
def day(k): return (date.today()+timedelta(days=k)).isoformat()
def mkshift(k=3,u=None,role='Opener'):
    return D.create_shift(uid(u) if u else None,D.get_week_start(date.fromisoformat(day(k))).isoformat(),day(k),'18:00','23:00',role,'',uid('admin'))
def mkrec(u,ci,co):
    with D.get_conn() as c:
        c.execute("insert into time_records (user_id,clock_in,clock_out) values (?,?,?)",(uid(u),ci,co)); c.commit()
        return c.execute("select max(id) from time_records").fetchone()[0]

# ================= storage =================
fresh()
ck('table exists',bool(sqlite3.connect(D.DB_PATH).execute("select 1 from sqlite_master where name='audit_log'").fetchone()))
ck('log_audit writes a row',D.log_audit(1,'Admin','x.test','hello','user',1,'lbl',{'a':1}) is True and len(log())==1)
con=sqlite3.connect(D.DB_PATH,timeout=1)
for sql,what in (("update audit_log set summary='x'",'UPDATE'),("delete from audit_log",'DELETE')):
    try: con.execute(sql); con.commit(); bad=True
    except sqlite3.DatabaseError: bad=False
    finally: con.rollback()
    ck(f'append-only: {what} refused',not bad)
con.close()
ck('row unchanged after attempts',len(log())==1 and log()[0]['summary']=='hello')
ck('timestamp is set',bool(log()[0]['created_at']))
_orig=D.get_conn
def boom(*a,**k): raise sqlite3.OperationalError('disk gone')
D.get_conn=boom; r=D.log_audit(1,'A','x.fail','s'); D.get_conn=_orig
ck('log_audit never raises when the DB write fails',r is False)
ck('non-JSON details are stringified, not fatal',D.log_audit(1,'A','x.obj','s',details={'d':date.today()}) is True)
ck('long summary is cut to 500',len(log('x.obj')[0]['summary'])<=500 and (D.log_audit(1,'A','x.long','y'*900) or True) and len(last('x.long')['summary'])==500)

# ================= time records =================
fresh(); adm=client('admin'); mgr=client('mgr')
rid=mkrec('amy',f'{day(-1)} 18:00:00',f'{day(-1)} 23:00:00')
adm_form=lambda **k: {**dict(clock_in=f'{day(-1)}T18:00',clock_out=f'{day(-1)}T23:00',break_mins='0',notes=''),**k}
mgr.post(f'/timeclock/edit/{rid}',data=adm_form())
ck('saving without changes logs nothing',log('time_record.edit')==[])
mgr.post(f'/timeclock/edit/{rid}',data=adm_form(clock_out=f'{day(-1)}T23:30',notes='stayed late'))
e=last('time_record.edit'); ck('edit logged',e is not None and e['actor_name']=='Mgr' and e['target_type']=='time_record' and e['target_id']==rid,e)
ch=det(e)['changes']; ck('only changed fields recorded',set(ch)=={'clock_out','notes'},ch)
ck('before/after values',ch['clock_out']==[f'{day(-1)} 23:00',f'{day(-1)} 23:30'] and ch['notes']==['','stayed late'],ch)
ck('summary names the employee and the change','Amy' in e['summary'] and '23:30' in e['summary'],e['summary'])
mgr.post(f'/timeclock/delete/{rid}'); ck('manager cannot delete a record (admin only)',log('time_record.delete')==[])
adm.post(f'/timeclock/delete/{rid}'); e=last('time_record.delete')
ck('delete logged with snapshot',e is not None and det(e)['snapshot']['user_id']==uid('amy') and det(e)['snapshot']['clock_out'].endswith('23:30'),e)
n0=len(log()); adm.post('/timeclock/delete/99999'); ck('deleting a missing record logs nothing',len(log())==n0)

# ================= accounts =================
fresh(); adm=client('admin'); mgr=client('mgr')
adm.post('/users/new',data=dict(username='dan',password='Sup3rSecretPw',full_name='Dan D',role='staff',email='',phone='',pin='4321',hourly_rate='12.5'))
e=last('user.create'); ck('user create logged',e is not None and 'dan' in e['summary'] and det(e)['role']=='staff',e)
alltext=lambda: ' '.join((r['summary'] or '')+(r['details'] or '')+(r['target_label'] or '') for r in log())
ck('new password / PIN never in the log','Sup3rSecretPw' not in alltext() and '4321' not in alltext())
d=uid('dan')
adm.post(f'/users/{d}/edit',data=dict(full_name='Dan D',role='staff',email='',phone='',pin='4321',active='1',hourly_rate='12.5'))
ck('no-change edit logs nothing',log('user.edit')==[])
adm.post(f'/users/{d}/edit',data=dict(full_name='Dan D',role='manager',email='d@x.y',phone='',pin='9999',active='1',hourly_rate='15'))
e=last('user.edit'); ch=det(e)['changes']
ck('edit: role, email, rate, pin recorded',set(ch)=={'role','email','hourly_rate','pin'},ch)
ck('edit: rate before/after',ch['hourly_rate']==['12.5','15'] and ch['role']==['staff','manager'],ch)
ck('edit: PIN value hidden',ch['pin']==['(hidden)','changed'] and '9999' not in alltext() and '4321' not in alltext())
adm.post(f'/users/{d}/reset-password',data=dict(new_password='AnotherSecret1')); e=last('user.reset_password')
ck('password reset logged without the password',e is not None and 'AnotherSecret1' not in alltext() and e['target_id']==d)
adm.post(f'/users/{d}/reset-pin'); ck('pin reset logged',last('user.reset_pin') is not None)
adm.post(f'/users/{d}/deactivate'); ck('deactivate logged',last('user.deactivate') is not None)
adm.post(f'/users/{d}/unlock'); ck('unlock logged',last('user.unlock') is not None)
t=client('dan'); t.post('/change-password',data=dict(current_password='AnotherSecret1',new_password='ThirdSecret22',confirm_password='ThirdSecret22'))
ck('own password change logged (no password)',last('user.password_change') is not None and 'ThirdSecret22' not in alltext())
mgr.post(f'/users/{d}/deactivate'); ck('manager blocked from account actions, nothing logged',len(log('user.deactivate'))==1)
adm.post(f'/users/{d}/delete'); e=last('user.delete')
ck('delete logged with snapshot',e is not None and det(e)['snapshot']['username']=='dan',e)
ck('entries by a deleted user survive',any(r['actor_name']=='Dan D' for r in log('user.password_change')) and len(log('user.password_change'))==1)
# failed guard actions are not logged
n0=len(log()); a=uid('admin')
adm.post(f'/users/{a}/edit',data=dict(full_name='Admin',role='staff',email='',phone='',pin='',active='1',hourly_rate='0'))
adm.post(f'/users/{a}/delete'); adm.post(f'/users/{a}/deactivate')
ck('refused last-admin actions are not logged',len(log())==n0,[r['action'] for r in log()[n0:]])

# ================= settings =================
fresh(); adm=client('admin')
adm.post('/settings/save',data=dict(section='payroll',weekly_ot_hours='40',daily_ot_hours='',ot_multiplier='1.5'))
ck('unchanged payroll save logs nothing',log('settings.update')==[])
adm.post('/settings/save',data=dict(section='payroll',weekly_ot_hours='45',daily_ot_hours='10',ot_multiplier='2'))
e=last('settings.update'); ch=det(e)['changes']
ck('payroll change logged with before/after',ch=={'weekly_ot_hours':['40','45'],'daily_ot_hours':['0','10'],'ot_multiplier':['1.5','2']},ch)
adm.post('/settings/save',data=dict(section='payroll',weekly_ot_hours='999',daily_ot_hours='',ot_multiplier='2'))
ck('rejected (invalid) settings not logged',len(log('settings.update'))==1)
adm.post('/settings/save',data=dict(section='writeups',suspension_threshold='5',suspension_enabled='1',lateness_minutes='20'))
e=last('settings.update'); ck('write-up settings change logged',e is not None and 'suspension_threshold' in det(e)['changes'] and det(e)['changes']['suspension_threshold'][1]=='5',e)
adm.post('/settings/save',data=dict(section='noshow',noshow_buffer_minutes='25'))
ck('no-show settings change logged',any('noshow_buffer_minutes' in (det(r) or {}).get('changes',{}) for r in log('settings.update')))

# ================= leave, swaps, claims, shifts =================
fresh(); adm=client('admin'); mgr=client('mgr')
s1=mkshift(3,'amy'); lid=D.create_leave_request(uid('amy'),'vacation',day(2),day(4),'trip')
mgr.post(f'/time-off/{lid}/review',data=dict(status='approved',admin_notes='ok'))
e=last('leave.review'); ck('leave approval logged',e is not None and 'Approved' in e['summary'] and 'Amy' in e['summary'] and '1 shift' in e['summary'],e)
ck('leave details',det(e)['status']=='approved' and det(e)['shifts_unassigned']==1,det(e))
n0=len(log('leave.review')); mgr.post(f'/time-off/{lid}/review',data=dict(status='denied'))
ck('re-reviewing a handled request logs nothing',len(log('leave.review'))==n0)
a,b=mkshift(5,'amy'),mkshift(6,'bob'); D.create_swap_request(uid('amy'),uid('bob'),a,b,'trade')
with D.get_conn() as c: sw=c.execute("select id from swap_requests").fetchone()[0]
mgr.post(f'/swaps/{sw}/review',data=dict(status='approved')); ck('swap not logged before target accepts',log('swap.review')==[])
D.respond_swap_as_target(sw,uid('bob'),True); mgr.post(f'/swaps/{sw}/review',data=dict(status='approved'))
e=last('swap.review'); ck('swap approval logged',e is not None and 'Amy' in e['summary'] and 'Bob' in e['summary'],e)
# claims
op=mkshift(8,None); c1,_=D.create_shift_claim(op,uid('amy')); c2,_=D.create_shift_claim(op,uid('bob'))
mgr.post(f'/open-shifts/claims/{c2}/reject'); ck('claim decline logged',last('claim.reject') is not None and 'Bob' in last('claim.reject')['summary'])
mgr.post(f'/open-shifts/claims/{c2}/reconsider'); ck('claim reconsider logged',last('claim.reconsider') is not None)
mgr.post(f'/open-shifts/claims/{c1}/approve'); e=last('claim.approve'); ck('claim approval logged',e is not None and 'Amy' in e['summary'],e)
n0=len(log('claim.approve')); mgr.post(f'/open-shifts/claims/{c1}/approve'); ck('failed claim approval not logged',len(log('claim.approve'))==n0)
# shifts
sh=mkshift(10,'cat')
mgr.post(f'/schedule/edit/{sh}',data=dict(user_id=uid('cat'),day_date=day(10),start_time='18:00',end_time='23:00',role_label='Opener',notes=''))
ck('shift edit without changes logs nothing',log('shift.edit')==[])
mgr.post(f'/schedule/edit/{sh}',data=dict(user_id=uid('bob'),day_date=day(10),start_time='18:00',end_time='02:00',role_label='Opener',notes=''))
e=last('shift.edit'); ch=det(e)['changes']; ck('shift edit: assignee and end time',ch=={'assigned_to':['Cat','Bob'],'end':['23:00','02:00']},ch)
mgr.post('/api/shift-move',json=dict(shift_id=sh,new_date=day(11))); e=last('shift.move')
ck('shift drag-move logged',e is not None and det(e)['changes']['date']==[day(10),day(11)],e)
n0=len(log('shift.move')); mgr.post('/api/shift-move',json=dict(shift_id=sh,new_date=day(11))); ck('move to same day not logged',len(log('shift.move'))==n0)
mgr.post(f'/schedule/delete/{sh}'); e=last('shift.delete'); ck('shift delete logged with snapshot',e is not None and det(e)['snapshot']['id']==sh,e)

# ================= write-ups & devices =================
fresh(); adm=client('admin'); mgr=client('mgr')
mgr.post('/writeups/new',data=dict(user_id=uid('amy'),notes='Late three times'))
e=last('writeup.create'); ck('writeup create logged',e is not None and 'Amy' in e['summary'] and det(e)['reason']=='Late three times',e)
with D.get_conn() as c: wid=c.execute("select id from writeups").fetchone()[0]
adm.post(f'/writeups/{wid}/delete'); e=last('writeup.delete'); ck('writeup delete logged with snapshot',e is not None and det(e)['snapshot']['user_id']==uid('amy'),e)
y=date.today()-timedelta(days=1)
D.create_shift(uid('bob'),D.get_week_start(y).isoformat(),y.isoformat(),'09:00','17:00','Opener','',uid('admin')); D.auto_draft_noshow_writeups()
with D.get_conn() as c: dr=c.execute("select id from writeups where status='draft'").fetchone()
if dr:
    mgr.post(f'/writeups/{dr[0]}/dismiss'); ck('draft dismissal logged',last('writeup.dismiss') is not None)
    D.auto_draft_noshow_writeups()
ck('(setup) a draft existed to dismiss',dr is not None)
D.update_writeup_settings(1,True,10,15)
D.create_shift(uid('cat'),D.get_week_start(y).isoformat(),y.isoformat(),'09:00','17:00','Closer','',uid('admin')); D.auto_draft_noshow_writeups()
with D.get_conn() as c: dr=c.execute("select id from writeups where status='draft' and user_id=?",(uid('cat'),)).fetchone()
if dr:
    adm.post(f'/writeups/{dr[0]}/confirm'); ck('draft confirmation logged',last('writeup.confirm') is not None)
    e=last('user.auto_suspend'); ck('automatic suspension logged as System',e is not None and e['actor_name']=='System' and e['actor_id'] is None and 'Cat' in e['summary'],e)
else: ck('(setup) draft for cat existed',False)
adm.post('/settings/devices/register',data=dict(label='Bar iPad')); e=last('device.register'); ck('device registration logged',e is not None and 'Bar iPad' in e['summary'])
ck('device token never in the log','bb_device' not in alltext())
with D.get_conn() as c: did=c.execute("select id from trusted_devices").fetchone()[0]
adm.post(f'/settings/devices/{did}/revoke'); e=last('device.revoke'); ck('device revoke logged with its label',e is not None and 'Bar iPad' in e['summary'],e)


# ================= shift creation =================
fresh(); mgr=client('mgr'); adm=client('admin')
form=lambda **k: {**dict(user_id=uid('amy'),day_date=day(5),start_time='18:00',end_time='23:00',role_label='Opener',notes='bring ID'),**k}
n0=len(log('shift.create')); mgr.post('/schedule/add',data=form())
e=last('shift.create'); ck('shift add logged',e is not None and e['actor_name']=='Mgr' and 'Amy' in e['summary'] and day(5) in e['summary'],e)
ck('snapshot has date/time/role/assignee/notes',det(e)['snapshot']=={'assigned_to':'Amy','date':day(5),'start':'18:00','end':'23:00','role':'Opener','notes':'bring ID'},det(e))
ck('no warnings key when there are none','warnings' not in det(e))
with D.get_conn() as c: sid=c.execute("select max(id) from shifts").fetchone()[0]
ck('entry points at the new shift id',e['target_id']==sid)
mgr.post('/schedule/add',data=form(user_id='',day_date=day(6))); e=last('shift.create'); ck('unassigned shift logged as Unassigned','Unassigned' in e['summary'],e)
mgr.post('/schedule/add',data=form(role_label='')); ck('invalid add (no role) is not logged',len(log('shift.create'))==2)
D.create_leave_request(uid('bob'),'vacation',day(7),day(7),'x')
with D.get_conn() as c: c.execute("update leave_requests set status='approved'"); c.commit()
mgr.post('/schedule/add',data=form(user_id=uid('bob'),day_date=day(7)))
mgr.post('/schedule/add',data=form(day_date=day(5)))   # overlaps Amy's first shift
e=last('shift.create'); ck('warnings are recorded with the entry','overlap' in ' '.join(det(e).get('warnings',[])).lower() and 'warnings' in e['summary'],det(e))
e=log('shift.create')[-2]; ck('leave warning recorded','time off' in ' '.join(det(e).get('warnings',[])).lower(),det(e))
ck('staff cannot add shifts (nothing logged)',(client('amy').post('/schedule/add',data=form(day_date=day(9))),len(log('shift.create')))[1]==4)
# template apply: one summary entry, not one per shift
tid=D.create_template('Weekend','',uid('admin'))
for dow in (4,5,6): D.add_template_slot(tid,dow,'18:00','23:00',None,'Bartender')
nm=date.today().replace(day=1)+timedelta(days=40); nm=nm.replace(day=1); ms=nm.strftime('%Y-%m')
adm.post(f'/templates/{tid}',data=dict(action='apply',month=ms))
r=log('shift.template'); ck('template apply logged once',len(r)==1,len(r))
d_=det(r[0]); ck('summary and details have the counts',d_['created']>=12 and 'Weekend' in r[0]['summary'] and len(d_['shift_ids'])==d_['created'],r[0]['summary'])
ck('per-shift creates are not logged for templates',len(log('shift.create'))==4)
adm.post(f'/templates/{tid}',data=dict(action='apply',month=ms)); r=log('shift.template')
ck('re-applying logs the skipped count',len(r)==2 and det(r[1])['created']==0 and det(r[1])['skipped']>=12,det(r[1]) if len(r)>1 else r)
adm.post(f'/templates/{tid}',data=dict(action='apply',month='')); ck('apply with no month logs nothing',len(log('shift.template'))==2)

# ================= first-run setup is recorded =================
D.DB_PATH=os.path.join(tempfile.mkdtemp(),'s.db'); D.init_db(); A._setup_done=False
t=A.app.test_client(); t.post('/setup',data=dict(username='owner',full_name='Olive Owner',password='Owner-pass-1',confirm='Owner-pass-1',confirm_password='Owner-pass-1'),environ_overrides={'REMOTE_ADDR':'127.0.0.1'})
e=last('system.setup'); ck('first-run setup logged',e is not None and e['actor_name']=='Olive Owner',e)

# ================= viewer =================
fresh(); adm=client('admin'); mgr=client('mgr'); amy=client('amy')
ck('admin can open the page',adm.get('/audit-log').status_code==200)
ck('manager cannot',mgr.get('/audit-log').status_code in (302,403))
ck('staff cannot',amy.get('/audit-log').status_code in (302,403))
ck('anonymous cannot',A.app.test_client().get('/audit-log').status_code in (302,401))
ck('nav link visible to admin only','Audit Log' in adm.get('/dashboard').get_data(as_text=True) and 'Audit Log' not in mgr.get('/dashboard').get_data(as_text=True))
ck('no write routes exist for the log',all(A.app.test_client().open('/audit-log',method=m).status_code in (302,401,403,405) for m in ('POST','PUT','DELETE')))
for i in range(120): D.log_audit(uid('mgr'),'Mgr','shift.edit',f'edited shift {i}','shift',i,f'S{i}',{'changes':{'role':['a','b']}})
D.log_audit(uid('admin'),'Admin','user.edit',"Edited <script>alert(1)</script> & 100%_x",'user',1,'x',{'changes':{'name':['<b>a</b>','b']}})
D.log_audit(uid('admin'),'Admin','timeXrecord.edit','decoy for LIKE escaping')
D.log_audit(uid('admin'),'Admin','time_record.edit','real time record entry')
h=adm.get('/audit-log').get_data(as_text=True)
ck('newest first, 50 per page','real time record entry' in h and h.count('<details')<=50 and 'edited shift 0<' not in h)
ck('pagination: page 2 works and keeps filters','edited shift' in adm.get('/audit-log?page=2&category=shift').get_data(as_text=True) and 'category=shift' in adm.get('/audit-log?category=shift').get_data(as_text=True))
ck('last page reachable',adm.get('/audit-log?page=3&category=shift').status_code==200 and 'edited shift 0<' in adm.get('/audit-log?page=3&category=shift').get_data(as_text=True))
ck('page beyond the end is empty, not an error',adm.get('/audit-log?page=999').status_code==200)
h=adm.get('/audit-log?category=time_record').get_data(as_text=True)
ck("category filter is exact ('_' is not a wildcard)",'real time record entry' in h and 'decoy for LIKE' not in h and 'edited shift' not in h)
h=adm.get(f'/audit-log?actor={uid("admin")}').get_data(as_text=True); ck('actor filter','real time record entry' in h and 'edited shift 5<' not in h)
ck('search filter (case-insensitive)','edited shift 77' in adm.get('/audit-log?q=SHIFT+77').get_data(as_text=True) and 'edited shift 76<' not in adm.get('/audit-log?q=SHIFT+77').get_data(as_text=True))
h=adm.get('/audit-log?q=100%25_x').get_data(as_text=True); ck('search treats % and _ literally','100%_x' in h and 'edited shift' not in h)
today=date.today().isoformat()
ck('date filter: today includes, tomorrow excludes','real time record entry' in adm.get(f'/audit-log?from={today}&to={today}').get_data(as_text=True) and 'Nothing logged' in adm.get(f'/audit-log?from={day(1)}').get_data(as_text=True))
for bad in ('?category=bogus','?actor=abc','?from=garbage','?page=-5','?page=abc','?q='+'x'*5000,'?to=2026-13-45'):
    r=adm.get('/audit-log'+bad); ck(f'bad input {bad[:25]} -> no error',r.status_code==200,r.status_code)
h=adm.get('/audit-log?q=script').get_data(as_text=True)
ck('summary and details are HTML-escaped','<script>alert(1)</script>' not in h and '&lt;script&gt;alert(1)&lt;/script&gt;' in h and '<b>a</b>' not in h)
ck('details show before and after','Before' in h and '&lt;b&gt;a&lt;/b&gt;' in h)
h=adm.get('/audit-log?category=system').get_data(as_text=True); ck('empty state',('Nothing logged' in h))
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
