#!/usr/bin/env python3
"""MINA: compare the candidate tree with the exact base, enforce invariants, then route tests."""
import argparse
from collections import Counter
from html.parser import HTMLParser
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.parse import urljoin, urlsplit, unquote
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
LEVELS = {1: '軽量', 2: '標準', 3: '厳格', 4: '最厳格'}
RASTER = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif', '.ico'}
HTML = {'.html', '.htm'}
CODE = {'.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.css', '.scss', '.svg'}
CONTROL = re.compile(r'(^|[/_.-])(ga4?|gtm|gsc|mina|analytics|tracking|consent|measure(?:ment)?|privacy|cookie|robots|cname|redirects?|build|deploy|generate|rebuild|publish|config|manifest|service-worker|sw|routes?)(?=[/_.-]|$)',re.I)
MEASUREMENT = re.compile(r'(^|[/_.-])(ga4?|gtm|gsc|mina|analytics|tracking|consent|measure(?:ment)?|privacy|cookie)(?=[/_.-]|$)',re.I)
TRACK = re.compile(r'googletagmanager|google-analytics|\bgtag\s*\(|\bGTM-[A-Z0-9]+\b|\bG-[A-Z0-9]{8,}\b|\bdataLayer\b|sendBeacon\s*\(',re.I)
VERSION = re.compile(r'\?v=[a-f0-9]{10}(?=["\'])')
KIKI_DERIVED = {'llms.txt','llms-full.txt','book.js','directory.js','routes.json','sitemap.xml','sitemap.txt'}
SENSITIVE = {'head','script','style','template','svg','noscript','textarea','iframe','object','button','select','option','form','title','code','pre'}
def git(*args):
    return subprocess.check_output(['git',*args])
def tree(ref):
    result={}
    for row in git('ls-tree','-r','-z',ref).split(b'\0'):
        if row:
            meta,p=row.split(b'\t',1)
            mode,kind,sha=meta.decode().split()
            result[p.decode()]=(mode,sha)
    return result
def read(ref,p):
    return git('show',ref+':'+p)
def local(url,site):
    u,s=urlsplit(url),urlsplit(site)
    if (u.scheme,u.netloc)!=(s.scheme,s.netloc) or not u.path.startswith(s.path): return None
    p=unquote(u.path[len(s.path):])
    return p+'index.html' if not p or p.endswith('/') else p
def size_delta(a,b):
    n=0
    while n<min(len(a),len(b)) and a[n]==b[n]: n+=1
    m=0
    while m<min(len(a),len(b))-n and a[-1-m]==b[-1-m]: m+=1
    return max(len(a),len(b))-n-m
# Skip comments and ordinary strings, including content: "url(...)". Resolve
# stylesheet paths relative to the CSS file, inline CSS against the HTML base.
CSS_REF = re.compile(r"""
    /\*.*?\*/ |
    (?:\burl\(\s*|@import\s+)
    (?:"(?P<dq>(?:\\.|[^"\\])*)"|'(?P<sq>(?:\\.|[^'\\])*)') |
    \burl\(\s*(?P<bare>(?:\\.|[^\\()"'\s])+)\s*\) |
    "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*'
""", re.I | re.S | re.X)
def css_refs(source):
    def unescape(m):
        if m[1]:
            value=int(m[1],16)
            return chr(value) if 0<value<=0x10ffff and not 0xd800<=value<=0xdfff else '\ufffd'
        return m[2] or ''
    for match in CSS_REF.finditer(source):
        ref=match['dq'] or match['sq'] or match['bare']
        if ref and not ref.startswith('#'):
            yield re.sub(r'\\(?:([0-9A-Fa-f]{1,6})\s?|\r?\n|(.))',unescape,ref)
def broken_css(data,rel,site,paths):
    base=urljoin(site,rel)
    return Counter(path for ref in css_refs(data) if (path:=local(urljoin(base,ref),site)) is not None and path not in paths)

class Page(HTMLParser):
    def __init__(self,raw):
        super().__init__(convert_charrefs=False)
        self.shape=[]; self.text=[]; self.controls=[]; self.active=[]; self.refs=[]
        self.ids=set(); self.articles=0; self.robots=[]; self.canon=[]; self.tracking=[]
        self.base=''; self.locks=[]; self.body=False; self.targets=set(); self.fragments=set()
        self.marks=set(); self.anchors=[]
        self.original=raw; self.feed(raw); self.close()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); src=a.get('src') or ''; href=a.get('href') or ''
        token=self.get_starttag_text()
        self.shape.append(token)
        if a.get('id'): self.marks.add(a['id'])
        if tag=='a' and a.get('name'): self.marks.add(a['name'])
        if tag in ('a','area') and '#' in href: self.anchors.append(href)
        if tag in ('image','use'):
            ref=href or a.get('xlink:href')
            if ref and not ref.startswith('#'): self.refs.append(ref)
        if a.get('style'): self.refs.extend(css_refs(a['style']))
        if tag=='body': self.body=True
        if a.get('id'): self.targets.add(a['id'])
        if tag=='a' and href.startswith('#') and len(href)>1: self.fragments.add(unquote(href[1:]))
        if tag in SENSITIVE: self.locks.append(tag)
        if tag=='article':
            self.articles+=1
            if a.get('id'): self.ids.add(a['id'])
        if tag=='base': self.base=href
        if tag=='meta' and (a.get('name') or '').lower() in ('robots','googlebot'):
            self.robots.append((a.get('content') or '').lower())
        if tag=='link' and 'canonical' in (a.get('rel') or '').lower().split(): self.canon.append(href)
        if tag in ('script','style','iframe','object','embed','form') or any(k.startswith('on') or (v or '').strip().lower().startswith(('javascript:','data:text/html')) for k,v in attrs):
            self.active.append(token)
        if (tag=='meta' and a.get('http-equiv')) or tag=='base' or (tag=='script' and CONTROL.search(src)):
            self.controls.append(token)
        if tag=='script' and (MEASUREMENT.search(src.split('?')[0]) or TRACK.search(src)): self.tracking.append(src.split('?')[0])
        if src: self.refs.append(src)
        if a.get('poster'): self.refs.append(a['poster'])
        if tag in ('a','area','link') and href and not href.startswith('#'): self.refs.append(href)
        if a.get('srcset') and not a['srcset'].startswith('data:'):
            self.refs.extend(x.strip().split()[0] for x in a['srcset'].split(',') if x.strip())
    def handle_endtag(self,tag):
        self.shape.append('</'+tag+'>')
        if tag=='body': self.body=False
        if tag in self.locks: self.locks.remove(tag)
    def handle_data(self,d):
        if 'style' in self.locks: self.refs.extend(css_refs(d))
        if not self.body or self.locks:
            self.shape.append(('fixed',d))
            if 'script' in self.locks or 'style' in self.locks: self.active.append(d)
            if 'script' in self.locks and TRACK.search(d):
                self.controls.append(d); self.tracking.append('inline-measurement')
        else:
            self.shape.append(('text',bool(d.strip()))); self.text.append(d)
    def handle_decl(self,d): self.shape.append(('decl',d))
    def handle_comment(self,d): self.shape.append(('comment',d))
    def handle_entityref(self,d): self.shape.append(('entity',d))
    def handle_charref(self,d): self.shape.append(('char',d))
    def missing(self,p,site,paths):
        base=urljoin(urljoin(site,p),self.base)
        links={local(urljoin(base,x),site) for x in self.refs}
        return {x for x in links if x is not None and x not in paths and x+'/index.html' not in paths}
    def private(self):
        return any(re.search(r'\b(noindex|none)\b',x) for x in self.robots)
def outside_articles(page):
    out=[]; depth=0
    for token in page.shape:
        if isinstance(token,str) and re.match(r'<article(?:\s|>)',token,re.I): depth+=1
        if not depth: out.append(token)
        if token=='</article>': depth-=1
    return out if depth==0 else None
def html_level(old,new):
    if old is None:
        if new.private() or new.controls or new.tracking: return 4
        if new.active: return 3
        return 2
    if (old.controls,old.robots,old.canon)!=(new.controls,new.robots,new.canon): return 4
    if old.active!=new.active: return 3
    if old.shape==new.shape and len(old.text)==len(new.text):
        diffs=[size_delta(a,b) for a,b in zip(old.text,new.text) if a!=b]
        return 1 if sum(diffs)<=40 and len(diffs)<=3 else 2
    if new.articles>old.articles and old.ids<=new.ids and outside_articles(old)==outside_articles(new) and outside_articles(new) is not None:
        # Match every old article, including its attributes, before accepting an append.
        articles=re.compile(r'<article(?:\s[^>]*)?>.*?</article>',re.I|re.S)
        before=articles.findall(old.original); after=articles.findall(new.original)
        if len(before)==old.articles and len(after)==new.articles and not (Counter(before)-Counter(after)): return 2
    return 3
def file_level(path,old,new):
    suffix=PurePosixPath(path).suffix.lower()
    if new is None or path.startswith(('.github/','.mina/','tools/','scripts/','tests/')) or CONTROL.search(path): return 4
    if suffix in HTML: return html_level(Page(old) if old is not None else None,Page(new))
    if suffix in RASTER: return 2
    if suffix in CODE: return 4 if TRACK.search(new) or TRACK.search(old or '') else 3
    if path in ('README.md','CHANGELOG.md'): return 4
    return 4
def scan(base,head,profile,config):
    if not re.fullmatch('[0-9a-f]{40}',base) or not int(base,16): raise ValueError('A valid base commit is required')
    subprocess.run(['git','merge-base','--is-ancestor',base,head],check=True)
    before,after=tree(base),tree(head)
    root=config.get('public_root','.').strip('./')
    prefix=root+'/' if root else ''
    site=config.get('site_url') or 'https://djnaoyaman.github.io/kikizake-university/'
    skip=config.get('exclude',[])
    def public(p):
        return p.startswith(prefix) and not any(x.startswith('.') for x in PurePosixPath(p).parts) and not any(p[len(prefix):].startswith(x.rstrip('/')+'/') for x in skip)
    old_paths={p[len(prefix):] for p in before if public(p)}
    new_paths={p[len(prefix):] for p in after if public(p)}
    changed=sorted(p for p in before.keys()|after.keys() if before.get(p)!=after.get(p))
    errors=[]; levels={}; derived=[]; viewed=[]; raster=[]
    kiki=profile=='kikizake'
    if 'index.html' not in new_paths: errors.append('missing public index.html')
    anchor_edits={}
    for p in changed:
        rel=p[len(prefix):] if public(p) else None
        if p not in after:
            if rel is not None or PurePosixPath(p).name in {'.nojekyll','CNAME'}: errors.append('published file removed: '+p)
            levels[p]=4; continue
        if after[p][0] not in ('100644','100755'):
            levels[p]=4
            if rel is not None and after[p][0] not in ('100644','100755'): errors.append('non-file at public path: '+p)
            continue
        ext=PurePosixPath(p).suffix.lower()
        if ext in RASTER:
            if rel is not None: raster.append(p)
            levels[p]=file_level(p,None,''); continue
        if ext not in HTML|CODE|{'.xml','.txt','.json'}:
            levels[p]=file_level(p,None,''); continue
        old=read(base,p).decode('utf-8-sig') if p in before else None
        new=read(head,p).decode('utf-8-sig')
        if rel is not None and not new.strip() and old and old.strip(): errors.append('emptied publication file: '+p)
        if rel is not None and config.get('analytics_mode') in ('excluded','search-only') and ext in HTML|CODE and TRACK.search(new):
            errors.append('tracking code in non-tracking site: '+p)
        if ext in HTML:
            # The Kiki generator also compares every output byte against the committed source.
            if kiki and rel is not None and p.endswith('index.html') and old and VERSION.sub('',old)==VERSION.sub('',new):
                derived.append(p); continue
            cur=Page(new); prev=Page(old) if old is not None else None
            if rel is not None:
                viewed.append(p)
                anchor_edits[rel]=(prev,cur)
                missing=cur.missing(rel,site,new_paths)-(prev.missing(rel,site,old_paths) if prev else set())
                errors.extend('new broken reference: '+p+' -> '+x for x in sorted(missing))
                if len(cur.canon)>1: errors.append('duplicate canonical: '+p)
                if prev:
                    if (prev.targets & cur.fragments) - cur.targets: errors.append('removed anchor target: '+p)
                    if prev.canon and prev.canon!=cur.canon: errors.append('canonical changed: '+p)
                    if prev.private()!=cur.private(): errors.append('indexability changed: '+p)
                    if Counter(prev.tracking)-Counter(cur.tracking): errors.append('measurement script removed: '+p)
                    if prev.articles>cur.articles or prev.ids-cur.ids: errors.append('article removed or renamed: '+p)
                    if len(''.join(prev.text).strip())>120 and len(''.join(cur.text).strip())<len(''.join(prev.text).strip())*.5: errors.append('large body loss: '+p)
            if kiki and rel is not None and p.endswith('index.html') and p!='_source/index.html' and '_source/index.html' in changed:
                derived.append(p); continue
            levels[p]=4 if CONTROL.search(p) or p.startswith(('.github/','.mina/','tools/','tests/')) else html_level(prev,cur)
        elif rel is not None and ext=='.css':
            issues=broken_css(new,rel,site,new_paths)-broken_css(old or '',rel,site,old_paths)
            errors.extend('new broken CSS asset: '+p+' -> '+x for x in sorted(issues))
            levels[p]=file_level(p,old,new)
        elif rel is not None and ext=='.xml' and 'sitemap' in p.lower():
            def urls(data):
                doc=ET.fromstring(data)
                values=[(e.text or '').strip() for e in doc.findall('./*/{*}loc')]
                if not values or len(values)!=len(set(values)) or any(not urlsplit(x).netloc for x in values): raise ValueError('invalid sitemap '+p)
                return set(values)
            a,b=urls(old) if old else set(),urls(new)
            if a-b: errors.append('lost sitemap URLs: '+p)
            if any(x not in new_paths and x+'/index.html' not in new_paths for x in (local(u,site) for u in b-a) if x is not None): errors.append('new sitemap URL has no file: '+p)
            levels[p]=2 if a<b else 4
        elif kiki and p in KIKI_DERIVED and '_source/index.html' in changed:
            derived.append(p)
        else:
            levels[p]=file_level(p,old,new)
            if rel is not None and ext=='.json': json.loads(new)
            if rel is not None and p.endswith('robots.txt') and old and old!=new:
                if re.findall(r'(?im)^\s*(?:User-agent|Disallow|Allow|Sitemap)\s*:.*',old)!=re.findall(r'(?im)^\s*(?:User-agent|Disallow|Allow|Sitemap)\s*:.*',new): errors.append('robots publication policy changed: '+p)
    # Verify new static section links and preserve existing targets even if
    # the referring document is unchanged. Only scan all pages on target loss.
    if anchor_edits:
        lost=set()
        for rel,(prev,cur) in anchor_edits.items():
            if prev:
                lost.update((rel,t) for t in prev.marks-cur.marks)
        targets={rel:cur.marks for rel,(_,cur) in anchor_edits.items()}
        def links(rel,page,paths):
            if page is None: return Counter()
            base_url=urljoin(urljoin(site,rel),page.base)
            result=Counter()
            for raw in page.anchors:
                u=urljoin(base_url,raw)
                path=local(u,site)
                if path is None: continue
                if path not in paths and path+'/index.html' in paths: path+='/index.html'
                fragment=unquote(urlsplit(u).fragment.split(':~:',1)[0])
                if not fragment or fragment.lower()=='top' or fragment.startswith(('/','!')): continue
                if path in paths and PurePosixPath(path).suffix.lower() in HTML:
                    result[path,fragment]+=1
            return result
        for rel,(prev,cur) in anchor_edits.items():
            active=links(rel,cur,new_paths)
            added=active-links(rel,prev,old_paths)
            for path,t in sorted(set(added)|(set(active)&lost)):
                if path not in targets:
                    targets[path]=Page(read(head,prefix+path).decode('utf-8-sig')).marks
                if t not in targets[path]:
                    errors.append('broken section link: '+rel+' -> '+path+'#'+t)
        if lost:
            for rel in sorted(new_paths-anchor_edits.keys()):
                if PurePosixPath(rel).suffix.lower() not in HTML: continue
                page=Page(read(head,prefix+rel).decode('utf-8-sig'))
                for path,t in sorted(set(links(rel,page,new_paths))&lost):
                    errors.append('removed linked section: '+rel+' -> '+path+'#'+t)
    for p in changed:
        if p in before and p in after and before[p][0]!=after[p][0]: levels[p]=4
    level=max(levels.values(),default=4)
    if level==1 and sum(p.endswith(('.html','.htm')) for p in levels)>3: level=2
    if any(p.startswith('design-src/') for p in changed): level=4
    if errors: level=4
    return dict(level=level,base=base,head=head,reasons=levels,generated=len(derived),html=viewed,images=raster,errors=errors)
def tests():
    def html(text): return '<html><head></head><body><p>'+text+'</p></body></html>'
    assert file_level('index.html',html('typo'),html('type'))==1
    assert file_level('index.html',html('abc'),html('x'*60))==2
    assert file_level('article.html',None,html('added'))==2
    assert file_level('poster.webp',None,'')==2
    assert file_level('index.html',html('abc'),html('<b>xyz</b>'))==3
    assert file_level('index.html',html('abc'),html('<script>run()</script>'))==3
    assert file_level('app.js','a','b')==3
    assert file_level('style.css',None,'p{}')==3
    assert file_level('index.html',html('abc'),html('<script>gtag("e")</script>'))==4
    for p in ['mina-measure.js','.github/workflows/qa.yml','build.py','data.unknown','robots.txt','routes.json']:
        assert file_level(p,None,'x')==4
    assert file_level('a.html',html('old'),None)==4
    article='<article id="a">one</article>'
    added=article+'<article id="b">two</article>'
    assert file_level('x.html',html(article),html(added))==2
    assert file_level('x.html',html(article),html(added).replace('<p>', '<p class="layout">'))==3
    assert file_level('x.html',None,html('<script>gtag("e")</script>'))==4
    print('Tier routing self-test passed')
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base'); parser.add_argument('--head',default='HEAD')
    parser.add_argument('--profile',default='auto'); parser.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    tests()
    if args.self_test: return
    config_path=HERE/'publication.json'
    if args.profile=='kikizake' or os.environ.get('GITHUB_REPOSITORY')=='djnaoyaman/kikizake-university':
        args.profile='kikizake'; config={'exclude':['tools','tests'],'analytics_mode':'consent'}
    else:
        config=json.loads(config_path.read_text())
    result=scan(args.base,git('rev-parse',args.head).decode().strip(),args.profile,config)
    level=result['level']
    label=f"L{level} {LEVELS[level]}"
    print(label,json.dumps(result,ensure_ascii=False))
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
            print(f"### MINA {label}\n\n比較元 `{result['base'][:12]}` ／ 対象 `{result['head'][:12]}` ／ 判定対象 {len(result['reasons'])} ／ 生成差分 {result['generated']} ／ 違反 {len(result['errors'])}",file=f)
    if 'RUNNER_TEMP' in os.environ: (Path(os.environ['RUNNER_TEMP'])/'mina-risk.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    if result['errors']: raise SystemExit('Publication invariants failed.')
    if 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:
            print('level='+str(level),file=f)
            print('raster='+str(bool(result['images'])).lower(),file=f)
if __name__=='__main__': main()
