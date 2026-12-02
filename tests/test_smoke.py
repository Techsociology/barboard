# // Run from anywhere: python tests/<this file>  (project root is found automatically) //
import os as _os, sys as _sys
_sys.argv[1:2] = _sys.argv[1:2] or [_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))]
import sys,os,re,json,tempfile
d=sys.argv[1]; os.chdir(d); sys.path.insert(0,d)
os.environ['BARBOARD_DB']=os.path.join(tempfile.mkdtemp(),'t.db')
import app as A; A.db.create_first_admin('admin','admin123','Administrator')
app=A.app; app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,SESSION_COOKIE_SECURE=False)
c=app.test_client()
r=c.post('/',data={'username':'admin','password':'admin123'},follow_redirects=False)
res={'login':r.status_code}
rules=[x for x in app.url_map.iter_rules() if 'GET' in x.methods and not x.arguments and x.endpoint not in ('static','logout')]
for x in sorted(rules,key=lambda x:x.rule):
    try: res[x.rule]=c.get(x.rule,follow_redirects=False).status_code
    except Exception as e: res[x.rule]='EXC '+type(e).__name__
def safe(f):
    try: return f().status_code
    except Exception as e: return 'EXC '+type(e).__name__
for p in ['/no-shows/settings','/settings/devices']:
    res['POST '+p]=safe(lambda:c.post(p))
    res['GET '+p]=safe(lambda:c.get(p))
res['POST /settings']=safe(lambda:c.post('/settings/save',data={'noshow_buffer_minutes':'12','suspension_threshold':'3','lateness_minutes':'15','suspension_enabled':'1','section':'noshow'}))
res['settings page after']=safe(lambda:c.get('/settings'))
res['login']=safe(lambda:c.post('/',data={'username':'admin','password':'admin123'}))
bad={k:v for k,v in res.items() if isinstance(v,str) or v>=500}
for k,v in sorted(res.items()): print(('FAIL ' if k in bad else 'PASS ')+f'{k} -> {v}')
extra=[]
if res.get('login')!=302: extra.append('login should redirect (302)')
if res.get('settings page after')!=200: extra.append('settings page should be 200')
for e in extra: print('FAIL '+e)
tot=len(res)+2; nf=len(bad)+len(extra)
print(f"\n{tot-nf}/{tot} passed"); sys.exit(1 if bad or extra else 0)
