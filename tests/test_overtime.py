# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,re,csv,io
root=sys.argv[1]; os.chdir(root); sys.path.insert(0,root)
os.environ['BARBOARD_DB']=os.path.join(tempfile.mkdtemp(),'ot.db')
import database as D, app as A
A.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,SESSION_COOKIE_SECURE=False)
fails=[];n=[0]
def ck(label,cond,extra=''):
    n[0]+=1; print(('PASS ' if cond else 'FAIL ')+label+(' '+str(extra)[:300] if not cond else ''))
    if not cond: fails.append(label)
def near(a,b): return abs(a-b)<0.006
def fresh():
    D.DB_PATH=os.path.join(tempfile.mkdtemp(),'x.db'); D.init_db()
    c=sqlite3.connect(D.DB_PATH)
    c.execute("insert into users(username,password,full_name,role,hourly_rate) values('admin',?,'Admin','admin',0)",(D.hash_password('admin123'),))
    c.execute("insert into users(username,password,full_name,role,hourly_rate) values('amy',?,'Amy','staff',20)",(D.hash_password('x'),))
    c.commit(); return c
def uid(c,u): return c.execute("select id from users where username=?",(u,)).fetchone()[0]
def rec(c,u,day,start,hours,linked=None,out=True,brk=0):
    from datetime import datetime,timedelta
    ci=datetime.fromisoformat(f"{day}T{start}:00"); co=ci+timedelta(hours=hours)
    c.execute("insert into time_records(user_id,clock_in,clock_out,break_mins,shift_id) values(?,?,?,?,?)",(uid(c,u),ci.isoformat(),co.isoformat() if out else None,brk,linked)); c.commit()
def setrules(w,d,m): D.update_payroll_rules(w,d,m)
def summ(a,b): return {r['username']:r for r in D.get_payroll_summary(a,b)}
W=['2026-11-23','2026-11-24','2026-11-25','2026-11-26','2026-11-27','2026-11-28','2026-11-29']  # Mon..Sun
WS,WE=W[0],W[-1]

# defaults on a brand-new DB and on an OLD db with no payroll_settings table
c=fresh(); r=D.get_payroll_rules(); ck('defaults 40 / off / 1.5',r=={'weekly_ot_hours':40.0,'daily_ot_hours':0.0,'ot_multiplier':1.5},r)
c.execute("drop table payroll_settings"); c.commit(); D.init_db(); r=D.get_payroll_rules(); ck('old database gets the default row (40/0/1.5)',r['weekly_ot_hours']==40 and r['ot_multiplier']==1.5,r)

# the original bug: record without a linked shift is NOT all overtime any more
c=fresh(); rec(c,'amy',W[0],'18:00',8,linked=None)
s=summ(WS,WE)['amy']; ck('unlinked 8h record = 8 regular, 0 OT, $160 (was $240)',near(s['regular_hours'],8) and near(s['overtime_hours'],0) and near(s['total_pay'],160),s)
# leaving late from a linked shift is no longer OT by itself
c=fresh(); c.execute("insert into shifts(user_id,week_start,day_date,start_time,end_time,role_label) values(?,?,?,?,?,?)",(uid(c,'amy'),WS,W[0],'18:00','02:00','Bartender')); c.commit()
rec(c,'amy',W[0],'18:00',8.5,linked=1); s=summ(WS,WE)['amy']; ck('30 min past shift end is NOT overtime under a weekly rule',near(s['overtime_hours'],0) and near(s['total_pay'],170),s)

# weekly rule: 9h x 5 = 45 -> 5 OT, all on Friday
c=fresh()
for d in W[:5]: rec(c,'amy',d,'10:00',9)
s=summ(WS,WE)['amy']; ck('45h week: 5 OT, 40 regular',near(s['overtime_hours'],5) and near(s['regular_hours'],40),s)
ck('pay = 40*20 + 5*20*1.5 = 950',near(s['total_pay'],950),s)
m=D.overtime_by_record(WS,WE); ids=[r['id'] for r in sorted(D.get_time_records(),key=lambda r:r['clock_in'])]
ck('overtime lands on the LAST hours (Fri only)',all(near(m[i],0) for i in ids[:4]) and near(m[ids[4]],5),m)
# records inserted out of order still allocate by time, not id
c=fresh()
for d in reversed(W[:5]): rec(c,'amy',d,'10:00',9)
m=D.overtime_by_record(WS,WE); byday={r['clock_in'][:10]:m[r['id']] for r in D.get_time_records()}
ck('allocation follows clock-in time, not row order',near(byday[W[4]],5) and all(near(byday[d],0) for d in W[:4]),byday)

# pay periods that cut a week in two
c=fresh()
for d in W[:5]: rec(c,'amy',d,'10:00',9)
a=summ(W[0],W[2]).get('amy'); b=summ(W[3],W[6]).get('amy')
ck('period Mon-Wed has 0 OT even though the week has 5',near(a['overtime_hours'],0),a)
ck('period Thu-Sun gets the 5 OT (week read in full)',near(b['overtime_hours'],5),b)
whole=summ(WS,WE)['amy']
ck('split periods add up to the whole week',near(a['total_pay']+b['total_pay'],whole['total_pay']),(a['total_pay'],b['total_pay'],whole['total_pay']))

# week boundaries: Sunday + Monday are different weeks
c=fresh(); rec(c,'amy','2026-11-22','10:00',30-0.0) if False else None
for d in ['2026-11-16','2026-11-17','2026-11-18','2026-11-19']: rec(c,'amy',d,'10:00',10)   # 40h in week of 16th
rec(c,'amy','2026-11-23','10:00',10)                                                          # Monday = new week
ck('Monday starts a fresh week (no OT carried over)',near(summ('2026-11-16','2026-11-29')['amy']['overtime_hours'],0))

# daily rule, alone and with weekly
c=fresh(); rec(c,'amy',W[0],'10:00',10); setrules(0,8,1.5)
ck('daily 8h only: a 10h day = 2 OT',near(summ(WS,WE)['amy']['overtime_hours'],2))
c=fresh()
for d in W[:5]: rec(c,'amy',d,'10:00',10)
setrules(40,8,1.5); s=summ(WS,WE)['amy']
ck('5x10h with daily 8 + weekly 40: 10 OT, not double counted',near(s['overtime_hours'],10) and near(s['regular_hours'],40),s)
c=fresh()
for d in W[:6]: rec(c,'amy',d,'10:00',8)
setrules(40,8,1.5); ck('6x8h with daily 8 + weekly 40: 8 weekly OT',near(summ(WS,WE)['amy']['overtime_hours'],8))
setrules(0,0,1.5); ck('weekly 0 + daily off = no overtime at all',near(summ(WS,WE)['amy']['overtime_hours'],0))
setrules(44,0,1.5); ck('weekly 44: 48h -> 4 OT',near(summ(WS,WE)['amy']['overtime_hours'],4))
setrules(40,0,2.0); s=summ(WS,WE)['amy']; ck('multiplier 2.0: 40*20 + 8*20*2 = 1120',near(s['total_pay'],1120),s)

# open record ignored; midnight crossing counts on the clock-in day; break minutes respected
c=fresh(); rec(c,'amy',W[0],'18:00',8,out=False); ck('open (no clock-out) record ignored',summ(WS,WE).get('amy') is None or near(summ(WS,WE)['amy']['total_hours'],0))
c=fresh(); rec(c,'amy',W[0],'20:00',10); setrules(0,8,1.5)
m=D.overtime_by_record(WS,WE); ck('shift over midnight counts on the day it started (2 OT)',near(sum(m.values()),2),m)
c=fresh(); rec(c,'amy',W[0],'10:00',10,brk=60); setrules(0,8,1.5); ck('break minutes are taken off before the daily limit (9h -> 1 OT)',near(sum(D.overtime_by_record(WS,WE).values()),1))

# pure function
r=D.allocate_overtime([(1,1,'2026-11-23T08:00:00',9),(2,1,'2026-11-24T08:00:00',9)],{'weekly_ot_hours':10,'daily_ot_hours':0,'ot_multiplier':1.5})
ck('allocate_overtime pure: 18h, limit 10 -> [0, 8]',near(r[1],0) and near(r[2],8),r)

# ALL PLACES AGREE: dashboard == payroll CSV == hours summary == per-record sum == time clock pages
c=fresh(); c.execute("insert into users(username,password,full_name,role,hourly_rate) values('bo',?,'Bo','staff',15)",(D.hash_password('x'),)); c.commit()
for d in W[:5]: rec(c,'amy',d,'10:00',9.5)
for d in W[:4]: rec(c,'bo',d,'12:00',8)
rec(c,'bo',W[5],'12:00',9,linked=None)           # unscheduled Saturday, 41h total
setrules(40,0,1.5)
sm=summ(WS,WE)
exp={'amy':(47.5-40,),'bo':(41-40,)}
ck('overtime hours per person (amy 7.5, bo 1.0)',near(sm['amy']['overtime_hours'],7.5) and near(sm['bo']['overtime_hours'],1.0),{k:v['overtime_hours'] for k,v in sm.items()})
total_summary=sum(r['total_pay'] for r in sm.values())
dash=D.get_dashboard_manager_data(WS,WS,WE)['payroll_this_week']
ck('dashboard payroll == sum of payroll summary',near(dash,total_summary),(dash,total_summary))
cl=A.app.test_client(); cl.post('/',data={'username':'admin','password':'admin123'})
r=cl.get(f'/reports/payroll-csv?start_date={WS}&end_date={WE}'); txt=r.get_data(as_text=True)
rows=list(csv.reader(io.StringIO(txt)))
hdr_i=[i for i,x in enumerate(rows) if x and x[0]=='Employee'][0]; hdr=rows[hdr_i]
csv_pay={x[1]:float(x[hdr.index('Total Pay')]) for x in rows[hdr_i+1:] if x}
csv_ot={x[1]:float(x[hdr.index('Overtime Hours')]) for x in rows[hdr_i+1:] if x}
ck('CSV pay == summary pay for every person',all(near(csv_pay[u],sm[u]['total_pay']) for u in sm),csv_pay)
ck('CSV overtime hours == summary',all(near(csv_ot[u],sm[u]['overtime_hours']) for u in sm),csv_ot)
ck('CSV states the rule and multiplier label','over 40 h in a Mon-Sun week' in txt and 'Overtime Pay (1.5x)' in txt and 'Daily OT' not in txt)
page=cl.get(f'/reports/hours-summary?start_date={WS}&end_date={WE}').get_data(as_text=True)
ck('Hours Summary page shows rule + sums match',('over 40 h in a Mon-Sun week' in page) and (f"{sm['amy']['total_pay']:.2f}" in page) and (f"{sm['bo']['total_pay']:.2f}" in page),)
pm=D.overtime_by_record(WS,WE)
by_rec=sum(((calc:=D.calc_hours(r))-pm[r['id']])*(20 if r['username']=='amy' else 15)+pm[r['id']]*1.5*(20 if r['username']=='amy' else 15) for r in D.get_time_records(start_date=WS,end_date=WE) if r['clock_out'])
ck('per-record overtime map sums to the same money',near(by_rec,total_summary),(by_rec,total_summary))
tc=cl.get(f'/timeclock/admin?start_date={WS}&end_date={WE}').get_data(as_text=True)
ck('admin time clock page shows 7.50 h and 1.00 h overtime',('7.50 h' in tc) and ('1.00 h' in tc) and 'Daily OT' not in tc)
# user page (log in as amy)
cu=A.app.test_client(); cu.post('/',data={'username':'amy','password':'x'}); tu=cu.get(f'/timeclock?from={WS}&to={WE}').get_data(as_text=True)
ck('staff time clock page shows own 7.50 h overtime',('7.50 h' in tu))
# changing the rule changes every place at once
setrules(50,0,1.5); sm2=summ(WS,WE); dash2=D.get_dashboard_manager_data(WS,WS,WE)['payroll_this_week']
ck('raise limit to 50: no OT anywhere, dashboard == summary',near(sm2['amy']['overtime_hours'],0) and near(dash2,sum(r['total_pay'] for r in sm2.values())))

# schedule warnings use the same weekly threshold
c=fresh()
def shift(c,u,day,sh,eh): c.execute("insert into shifts(user_id,week_start,day_date,start_time,end_time,role_label) values(?,?,?,?,?,?)",(uid(c,u),WS,day,sh,eh,'Bartender')); c.commit()
for d in W[:5]: shift(c,'amy',d,'10:00','19:30')     # 9.5h x5 = 47.5
setrules(40,0,1.5); f=D.get_overtime_flags(WS); ck('schedule warning at 40: 7.5 over',len(f)==1 and near(f[0]['overtime_hours'],7.5),f)
setrules(48,0,1.5); ck('schedule warning respects weekly 48 (47.5 -> none)',D.get_overtime_flags(WS)==[])
setrules(44,0,1.5); f=D.get_overtime_flags(WS); ck('weekly 44 -> 3.5 over',len(f)==1 and near(f[0]['overtime_hours'],3.5),f)
setrules(0,0,1.5); ck('weekly 0 -> no schedule warnings',D.get_overtime_flags(WS)==[])

# Settings screen
c=fresh(); ca=A.app.test_client(); ca.post('/',data={'username':'admin','password':'admin123'})
pg=ca.get('/settings').get_data(as_text=True)
ck('Settings shows Payroll & Overtime panel with defaults',('Payroll &amp; Overtime' in pg or 'Payroll & Overtime' in pg) and 'name="weekly_ot_hours"' in pg and 'value="40"' in pg and 'value="1.5"' in pg)
r=ca.post('/settings/save',data={'section':'payroll','weekly_ot_hours':'44','daily_ot_hours':'','ot_multiplier':'1.25'},follow_redirects=True)
ck('save valid rule (blank daily = off)',D.get_payroll_rules()=={'weekly_ot_hours':44.0,'daily_ot_hours':0.0,'ot_multiplier':1.25} and b'settings saved' in r.data.lower(),D.get_payroll_rules())
for bad in ({'weekly_ot_hours':'200','daily_ot_hours':'0','ot_multiplier':'1.5'},{'weekly_ot_hours':'40','daily_ot_hours':'30','ot_multiplier':'1.5'},{'weekly_ot_hours':'40','daily_ot_hours':'0','ot_multiplier':'0.5'},{'weekly_ot_hours':'abc','daily_ot_hours':'0','ot_multiplier':'1.5'},{'weekly_ot_hours':'-1','daily_ot_hours':'0','ot_multiplier':'1.5'},{'weekly_ot_hours':'40','daily_ot_hours':'0','ot_multiplier':'nan'},{'weekly_ot_hours':'nan','daily_ot_hours':'0','ot_multiplier':'1.5'}):
    r=ca.post('/settings/save',data={'section':'payroll',**bad},follow_redirects=True)
    ck(f'invalid {bad} rejected, rule unchanged',D.get_payroll_rules()['weekly_ot_hours']==44.0 and D.get_payroll_rules()['ot_multiplier']==1.25 and b'not saved' in r.data.lower(),D.get_payroll_rules())
c.execute("insert into users(username,password,full_name,role) values('mgr',?,'Mgr','manager')",(D.hash_password('x'),)); c.commit()
cm=A.app.test_client(); cm.post('/',data={'username':'mgr','password':'x'})
r=cm.post('/settings/save',data={'section':'payroll','weekly_ot_hours':'10','daily_ot_hours':'0','ot_multiplier':'1.5'}); ck('manager cannot change payroll rules',D.get_payroll_rules()['weekly_ot_hours']==44.0 and r.status_code in (302,403))
print(f"\n{n[0]-len(fails)}/{n[0]} passed"); sys.exit(1 if fails else 0)
