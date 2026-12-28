"""Compare selected public files to the release commit without executing scripts."""
import concurrent.futures as cf
import hashlib
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import quote
from urllib.request import Request,urlopen
import json

repo=os.environ['GITHUB_REPOSITORY']
name=repo.split('/')[1]
assert repo.startswith('djnaoyaman/') and os.environ.get('GITHUB_EVENT_NAME')=='push'
config=Path(__file__).with_name('publication.json')
cfg=json.loads(config.read_text()) if config.exists() else {}
prefix='https://djnaoyaman.github.io/'+(name+'/' if name!='djnaoyaman.github.io' else '')
assert cfg.get('site_url',prefix)==prefix
root=Path(cfg.get('public_root','.'))
paths=['index.html','sitemap.xml']
if name=='kikizake-university':
    paths+=['radio/index.html','essays/index.html','essays/e13/index.html','radio/shiwa-kingyo-logo.png','radio/mineralion-logo.png','directory.js','mina.js']
if name=='tetsugaku-collection': paths+=['collection.js','routes.js','prints/gate.webp']
paths+=cfg.get('live_samples',[])
expected={}
for p in set(paths):
    assert not p.startswith('/') and '..' not in Path(p).parts
    expected[p]=hashlib.sha256((root/p).read_bytes()).digest()
def match(p):
    url=prefix+quote(p.removesuffix('index.html') if Path(p).name=='index.html' else p)
    try:
        with urlopen(Request(url,headers={'Cache-Control':'no-cache','User-Agent':'MINA-publication-check/2'}),timeout=12) as result:
            return result.status==200 and result.url==url and hashlib.sha256(result.read()).digest()==expected[p]
    except (OSError,ValueError) as e:
        print(p,str(e))
        return False

def api(path):
    request=Request('https://api.github.com/repos/'+repo+'/'+path,
                    headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],
                             'Cache-Control':'no-cache'})
    with urlopen(request,timeout=15) as response:
        return json.load(response)

def confirm_pages(previous=None):
    sha=os.environ['GITHUB_SHA']
    for attempt in range(24):
        if attempt:
            time.sleep(10)
        if api('branches/main')['commit']['sha']!=sha:
            raise SystemExit('main moved during public verification')
        runs=api('actions/runs?branch=main&event=dynamic&per_page=20')['workflow_runs']
        pages=[r for r in runs if r['path']=='dynamic/pages/pages-build-deployment' and r['head_branch']=='main']
        if not pages or pages[0]['head_sha']!=sha:
            if previous or any(r['head_sha']==sha for r in pages):
                raise SystemExit('Pages release was superseded')
            continue
        run=pages[0]
        if run['status']!='completed':
            if previous:
                raise SystemExit('Pages restarted during public verification')
            continue
        identity=(run['id'],run['run_attempt'])
        if run['conclusion']!='success' or (previous and identity!=previous):
            raise SystemExit('Unsuccessful or changed Pages release '+run['html_url'])
        jobs=api(f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs")['jobs']
        if not any(j['name']=='deploy' and j['conclusion']=='success' and j['head_sha']==sha for j in jobs):
            raise SystemExit('Missing successful Pages deploy job for '+sha)
        print('Pages published',sha,run['html_url'],flush=True)
        return identity
    raise SystemExit('Pages deployment not confirmed for '+sha)

release=confirm_pages()
pending=set(paths)
with cf.ThreadPoolExecutor(max_workers=4) as pool:
    for delay in [0,10,20,30,45,60,75]:
        time.sleep(delay)
        queued=sorted(pending)
        for p,ok in zip(queued,pool.map(match,queued)):
            if ok: pending.remove(p)
        if not pending: break
        print('Waiting for Pages:',sorted(pending),flush=True)
confirm_pages(release)
summary=f"Public files matching {os.environ['GITHUB_SHA'][:12]}: {len(expected)-len(pending)}/{len(expected)}"
print(summary)
with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
    print(summary,file=f)
    for p in sorted(expected):print('-',p,'(pending)' if p in pending else '(verified)',file=f)
if pending: raise SystemExit('Check the Pages deployment and current main before reverting any change.')
