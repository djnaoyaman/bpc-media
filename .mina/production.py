"""Confirm the candidate and the most recent successful Pages deployment before release."""
import json, os, subprocess
from urllib.request import Request, urlopen
from pathlib import Path
env=os.environ
repo=env['GITHUB_REPOSITORY']
event=json.loads(Path(env['GITHUB_EVENT_PATH']).read_text())
def api(path):
    req=Request('https://api.github.com/repos/'+repo+'/'+path,
                headers={'Authorization':'Bearer '+env['GH_TOKEN'],'Accept':'application/vnd.github+json'})
    with urlopen(req,timeout=30) as res:
        return json.load(res)
def rev(ref):
    return subprocess.check_output(['git','rev-parse',ref],text=True).strip()
head=rev('HEAD')
assert head==env['GITHUB_SHA']
tip=api('branches/main')['commit']['sha']
if env['GITHUB_EVENT_NAME']=='pull_request':
    pr=event['pull_request']
    current=api('pulls/'+str(event['number']))
    base=pr['base']['sha']
    assert current['state']=='open' and current['base']['ref']=='main'
    assert base==tip==current['base']['sha']==rev('HEAD^1'), 'main moved'
    assert pr['head']['sha']==current['head']['sha']==rev('HEAD^2'), 'candidate moved'
else:
    base=event['before']
    assert head==tip==event['after'] and rev('HEAD^1')==base, 'unexpected main history'
runs=api('actions/runs?branch=main&event=dynamic&per_page=100')['workflow_runs']
pages=[r for r in runs if r['name']=='pages build and deployment' and r['head_sha']!=head]
assert pages and pages[0]['conclusion']=='success' and pages[0]['head_sha']==base, 'Wait for successful Pages deployment of base before retrying'
print('Production base:',base,pages[0]['html_url'],'candidate:',head)
