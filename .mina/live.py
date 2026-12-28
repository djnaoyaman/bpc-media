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
pending=set(paths)
with cf.ThreadPoolExecutor(max_workers=4) as pool:
    for delay in [0,10,20,30,45,60,75]:
        time.sleep(delay)
        queued=sorted(pending)
        for p,ok in zip(queued,pool.map(match,queued)):
            if ok: pending.remove(p)
        if not pending: break
        print('Waiting for Pages:',sorted(pending),flush=True)
summary=f"Public files matching {os.environ['GITHUB_SHA'][:12]}: {len(expected)-len(pending)}/{len(expected)}"
print(summary)
with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
    print(summary,file=f)
    for p in sorted(expected):print('-',p,'(pending)' if p in pending else '(verified)',file=f)
if pending: raise SystemExit('Check the Pages deployment and current main before reverting any change.')
