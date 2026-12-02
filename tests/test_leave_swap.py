# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,tempfile,sqlite3,logging
fails=[]
def ck(label,cond):
    print(('PASS ' if cond else 'FAIL ')+label)
    if not cond: fails.append(label)
from datetime import date,timedelta
d=sys.argv[1];os.chdir(d);sys.path.insert(0,d)
tmp=tempfile.mkdtemp();dbp=os.path.join(tmp,'t.db');os.environ['BARBOARD_DB']=dbp
logging.disable(logging.CRITICAL)
import database as D
D.init_db(); D.create_first_admin('admin','admin123','Administrator')
for u,r in [('mgr','manager'),('a','staff'),('b','staff'),('c','staff')]:
    D.create_user(u,'pass1234',u.upper(),r,email=f'{u}@x.com',phone='5',pin='1111',hourly_rate=10.0)
con=sqlite3.connect(dbp);con.row_factory=sqlite3.Row
ids={r['username']:r['id'] for r in con.execute("select id,username from users")}
adm=ids['admin'];yest=date.today()-timedelta(days=1)
cols=[r[1] for r in con.execute("pragma table_info(time_records)")]
print("time_records cols:",cols)
def shift(u,day=yest,st='09:00',en='17:00'):
    return D.create_shift(ids[u],D.get_week_start(day).isoformat(),day.isoformat(),st,en,'Bartender','',adm)
def clock(u,day=yest):
    con.execute("insert into time_records (user_id,clock_in,clock_out) values (?,?,?)",(ids[u],f"{day.isoformat()} 09:05:00",f"{day.isoformat()} 17:00:00"));con.commit()
def drafts():
    return sorted(r['username'] for r in con.execute("select u.username from writeups w join users u on u.id=w.user_id where w.status='draft'"))
def reset():
    con.execute("delete from writeups");con.execute("delete from shifts");con.execute("delete from time_records");con.execute("delete from swap_requests");con.execute("delete from leave_requests");con.commit()

# ---- A. approved leave covering a scheduled shift
sa=shift('a')
rid=D.create_leave_request(ids['a'],'vacation',(yest-timedelta(days=1)).isoformat(),(yest+timedelta(days=1)).isoformat(),'trip')
D.review_leave_request(rid,'approved',ids['mgr'])
st=con.execute("select status from leave_requests where id=?",(rid,)).fetchone()['status']
still=con.execute("select user_id from shifts where id=?",(sa,)).fetchone()['user_id']==ids['a']
D.auto_draft_noshow_writeups()
print(f"A. leave status={st}, shift still assigned to A={still}, drafts={drafts()}  -> {'CLAIM CONFIRMED: drafted despite approved leave' if drafts()==['a'] else 'claim wrong'}")
ck('A: approved leave -> no no-show draft',drafts()==[])
reset()
# ---- B. approved 1-for-0 swap: A gives shift to B, B works, A does not
sa=shift('a');D.create_swap_request(ids['a'],ids['b'],sa,None,'cover me')
sw=con.execute("select id from swap_requests").fetchone()['id']
D.respond_swap_as_target(sw,ids['b'],True);D.review_swap_request(sw,'approved',ids['mgr'])
owner=con.execute("select user_id from shifts where id=?",(sa,)).fetchone()['user_id']
clock('b');D.auto_draft_noshow_writeups()
print(f"B. after approved swap shift owner={'B' if owner==ids['b'] else 'A'}, B clocked in, A did not -> drafts={drafts()}  -> {'OK: nobody drafted' if drafts()==[] else 'PROBLEM'}")
ck('B: approved swap, new owner worked -> nobody drafted',drafts()==[])
reset()
# ---- C. approved swap, new owner does NOT show
sa=shift('a');D.create_swap_request(ids['a'],ids['b'],sa,None,'cover me')
sw=con.execute("select id from swap_requests").fetchone()['id']
D.respond_swap_as_target(sw,ids['b'],True);D.review_swap_request(sw,'approved',ids['mgr'])
clock('a');D.auto_draft_noshow_writeups()   # A shows up anyway, B (new owner) does not
print(f"C. new owner B no-shows, A clocked in -> drafts={drafts()}  -> {'OK: drafted for B only' if drafts()==['b'] else 'PROBLEM'}")
ck('C: approved swap, new owner no-shows -> draft for new owner only',drafts()==['b'])
reset()
# ---- D. swap still PENDING (not approved): shift stays with requester
sa=shift('a');D.create_swap_request(ids['a'],ids['b'],sa,None,'cover me');D.auto_draft_noshow_writeups()
print(f"D. swap pending, nobody shows -> drafts={drafts()}  -> {'shift still counted against A (expected)' if drafts()==['a'] else 'other'}")
ck('D: pending swap -> shift still counts against requester',drafts()==['a'])
reset()
# ---- E. two-way swap, nobody shows
sa=shift('a');sb=shift('b');D.create_swap_request(ids['a'],ids['b'],sa,sb,'trade')
sw=con.execute("select id from swap_requests").fetchone()['id']
D.respond_swap_as_target(sw,ids['b'],True);D.review_swap_request(sw,'approved',ids['mgr']);D.auto_draft_noshow_writeups()
print(f"E. two-way swap approved, nobody shows -> drafts={drafts()}")
ck('E: two-way swap, nobody shows -> both drafted',drafts()==['a','b'])
reset()
# ---- F. swap approved AFTER a draft was already created for the original owner
sa=shift('a');D.auto_draft_noshow_writeups();before=drafts()
D.create_swap_request(ids['a'],ids['b'],sa,None,'late paperwork')
sw=con.execute("select id from swap_requests").fetchone()['id']
D.respond_swap_as_target(sw,ids['b'],True);D.review_swap_request(sw,'approved',ids['mgr']);clock('b');D.auto_draft_noshow_writeups()
print(f"F. draft existed for A, swap approved afterwards, B worked -> drafts before={before} after={drafts()}  -> {'old draft for A stays pending (manager must dismiss)' if drafts()==['a'] else 'other'}")
ck('F: earlier draft for original owner stays pending',before==['a'] and drafts()==['a'])

print(f"\n{6-len(fails)}/6 passed")
sys.exit(1 if fails else 0)
