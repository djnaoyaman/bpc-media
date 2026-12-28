"""Render local release files at their canonical URLs, with external traffic blocked."""
from playwright.sync_api import sync_playwright
from urllib.parse import urlsplit,unquote,quote
from pathlib import Path
import json,os
from risk import tree,HTML
cfg=json.loads(Path(__file__).with_name('publication.json').read_text())
plan=json.loads((Path(os.environ['RUNNER_TEMP'])/'mina-risk.json').read_text())
root=Path(cfg['public_root']).resolve()
prefix=cfg['site_url']
site=urlsplit(prefix)
def serve(route):
    u=urlsplit(route.request.url)
    if u.netloc!=site.netloc or not u.path.startswith(site.path):
        return route.abort()
    file=(root/unquote(u.path[len(site.path):])).resolve()
    if file.is_dir():file=file/'index.html'
    if not file.is_relative_to(root) or not file.is_file():return route.fulfill(status=404,body='Missing')
    if route.request.resource_type=='media':
        return route.fulfill(status=204,body='')
    route.fulfill(path=file)
def controls(page):
    kind=cfg['interaction']
    btn=page.locator(cfg['selector']).first
    btn.wait_for(state='attached',timeout=5000)
    if kind=='toggle':
        old=btn.get_attribute('aria-pressed')
        btn.evaluate('(button)=>button.click()')
        page.wait_for_function("([selector,old])=>document.querySelector(selector).getAttribute('aria-pressed')!==old",arg=[cfg['selector'],old],timeout=4000)
    if kind=='filter':
        assert page.locator('.card:not([hidden])').count()>=36
        btn.fill('zzzzzz-no-result')
        assert page.locator('.card:not([hidden])').count()==0
        btn.fill('')
        assert page.locator('.card:not([hidden])').count()>=36
    if kind=='share':
        assert page.locator('#shareManualUrl').input_value()==prefix
    if kind=='editor':
        assert page.locator('#duplicate').count()==1 and page.locator('#export').count()==1
pages=set(['index.html']+cfg['samples'])
for p in (tree('HEAD') if plan['level']==4 else plan['html']):
    path=Path(p).resolve()
    if path.is_relative_to(root) and path.suffix.lower() in HTML:
        rel=path.relative_to(root)
        if rel.parts[0] not in cfg['exclude'] and not any(k.startswith('.') for k in rel.parts):
            pages.add(rel.as_posix())
with sync_playwright() as pw:
    for engine,width in [(pw.chromium,1366),(pw.webkit,390)]:
        browser=engine.launch()
        ctx=browser.new_context(viewport={'width':width,'height':860},service_workers='block',reduced_motion='reduce')
        ctx.route('**/*',serve)
        page=ctx.new_page()
        errors=[]
        page.on('pageerror',lambda err:errors.append(str(err)))
        for p in sorted(pages):
            url=prefix+quote(p.removesuffix('index.html') if Path(p).name=='index.html' else p)
            response=page.goto(url,wait_until='load',timeout=20000)
            assert response and response.ok,(p,response)
            if p=='index.html':controls(page)
            assert page.title().strip() and page.locator('body').count(),p
            if p=='index.html' or p in cfg['samples']:
                assert page.locator('body').inner_text().strip(),p
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2'),('overflow',width,p)
            assert not errors,(p,errors)
        print(engine.name,width,len(pages),'OK',flush=True)
        browser.close()
