#!/usr/bin/env python3
"""MINA publication contract v1. Read-only validation; never deploys or sends analytics."""
import argparse, hashlib, json, os, re, subprocess, tempfile
from pathlib import Path, PurePosixPath
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, unquote
from xml.etree import ElementTree as ET

VERSION = "1.0.0"
PROTECTED = {".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".jpg", ".jpeg", ".png", ".webp", ".avif", ".svg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".pdf", ".mp4", ".webm", ".mp3", ".ogg", ".xml", ".json", ".txt", ".webmanifest"}
ANALYTICS = re.compile(r"(?:googletagmanager\.com|google-analytics\.com|\bgtag\s*\(|\bGTM-[A-Z0-9]+\b|\bG-[A-Z0-9]{8,}\b)",re.I)
HTML = {".html", ".htm"}
class Page(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=True);self.canonical=[];self.robots=[];self.assets=[];self.base=None
        self.feed(raw.decode("utf-8",errors="replace"))
    def handle_starttag(self, tag, attrs):
        a=dict(attrs);rel=set((a.get("rel") or "").lower().split())
        if tag=="base" and self.base is None:self.base=a.get("href")
        if tag=="link" and "canonical" in rel:self.canonical.append(a.get("href") or "")
        if tag=="meta" and (a.get("name") or "").lower() in {"robots","googlebot"}:self.robots.append(a.get("content") or "")
        if tag in {"script","img","source","video","audio","track","embed","iframe"} and a.get("src"):self.assets.append(a["src"])
        if tag=="video" and a.get("poster"):self.assets.append(a["poster"])
        if tag=="link" and rel.intersection({"stylesheet","icon","apple-touch-icon","manifest","preload","modulepreload"}) and a.get("href"):self.assets.append(a["href"])
        if a.get("srcset") and not a["srcset"].startswith("data:"):
            self.assets.extend(x.strip().split()[0] for x in a["srcset"].split(",") if x.strip())
    @property
    def noindex(self):return any(re.search(r"\b(noindex|none)\b",s,re.I) for s in self.robots)

def run(*args, cwd=None):return subprocess.check_output(args,cwd=cwd)
def files(ref):
    rows=run("git","ls-tree","-r","-z",ref).split(b"\0")
    return {r.split(b"\t",1)[1].decode():r.split(b"\t",1)[0].decode().split()[2] for r in rows if r and r.split(b"\t",1)[0].split()[1]==b"blob"}
def blob(ref,path):return run("git","show",f"{ref}:{path}")
def norm_config(c):
    root=c["public_root"].strip("/")
    if root==".":root=""
    assert not root.startswith(".") and ".." not in PurePosixPath(root).parts,"unsafe public_root"
    site=c["site_url"];u=urlsplit(site)
    assert u.scheme=="https" and u.netloc and site.endswith("/") and not (u.query or u.fragment),"site_url must be a canonical HTTPS directory URL"
    assert c["source_mode"] in {"static","generated"}, "declare source mode"
    assert c["analytics_mode"] in {"search-only","consent","excluded"}, "declare existing privacy mode"
    return root,site
def public_paths(all_files,root,exclude):
    prefix=root+"/" if root else ""
    found={}
    for p,h in all_files.items():
        if not p.startswith(prefix):continue
        rel=p[len(prefix):]
        if any(x.startswith(".") for x in PurePosixPath(rel).parts):continue
        if any(rel==e.rstrip("/") or rel.startswith(e.rstrip("/")+"/") for e in exclude):continue
        if PurePosixPath(rel).suffix.lower() in PROTECTED:found[rel]=h
    return found
def page_url(site,rel):
    return urljoin(site,rel[:-10] if rel.endswith("index.html") else rel)
def asset_path(url,site):
    u,s=urlsplit(url),urlsplit(site)
    if (u.scheme,u.netloc)!=(s.scheme,s.netloc) or not u.path.startswith(s.path):return None
    rel=unquote(u.path[len(s.path):])
    return rel+"index.html" if rel.endswith("/") or not rel else rel
def missing(p,rel,site,paths):
    url=urljoin(page_url(site,rel),p.base or "")
    return {asset for raw in p.assets if (asset:=asset_path(urljoin(url,raw),site)) is not None and asset not in paths and asset+"/index.html" not in paths}
def sitemap(raw):
    doc=ET.fromstring(raw)
    tag=doc.tag.rsplit("}",1)[-1]
    if tag not in {"urlset","sitemapindex"}:raise ValueError("unknown sitemap type")
    urls=[(e.text or "").strip() for e in doc.findall("./*/{*}loc")]
    if not urls or len(urls)!=len(set(urls)) or any(urlsplit(x).scheme not in {"http","https"} or not urlsplit(x).netloc for x in urls):raise ValueError("sitemap empty, duplicate or invalid URL")
    return set(urls)
def compare(config,base,head,read):
    root,site=norm_config(config);prefix=root+"/" if root else "";errors=[];notes=[]
    old=public_paths(base,root,config.get("exclude",[]));new=public_paths(head,root,config.get("exclude",[]))
    if "index.html" not in new:errors.append("missing publication entry index.html")
    deleted=sorted(set(old)-set(new))
    if deleted:errors.extend("removed published file: "+x for x in deleted)
    for p in config.get("required_files",[]):
        if p not in new:errors.append("required publication file missing: "+p)
    changed=[p for p in new if new[p]!=old.get(p)]
    for p in changed:
        suffix=PurePosixPath(p).suffix.lower()
        raw=read("head",prefix+p)
        if suffix in HTML:
            a=Page(raw);b=Page(read("base",prefix+p)) if p in old else None
            if b:
                if b.canonical and a.canonical!=b.canonical:errors.append("canonical changed: "+p)
                if a.noindex!=b.noindex:errors.append("indexability changed: "+p)
            if len(a.canonical)>1:errors.append("duplicate canonical: "+p)
            before=missing(b,p,site,old) if b else set()
            after=missing(a,p,site,new)
            errors.extend("new missing local asset: "+p+" -> "+x for x in sorted(after-before))
        if p.endswith(".xml") and "sitemap" in PurePosixPath(p).name:
            try:
                after=sitemap(raw);before=sitemap(read("base",prefix+p)) if p in old else set()
                errors.extend("sitemap URL removed: "+p+" -> "+x for x in sorted(before-after))
            except (ET.ParseError,ValueError) as e:errors.append("invalid sitemap: "+p+" "+str(e))
        if config["analytics_mode"] in {"search-only","excluded"} and suffix in HTML|{".js",".mjs",".cjs"}:
            if ANALYTICS.search(raw.decode("utf8",errors="replace")):errors.append("analytics signature in non-tracking publication: "+p)
    # No change to published files may remove the approved privacy/SEO fixtures or output root.
    for p in config.get("required_repo_files",[]):
        if p not in head:errors.append("required existing regression test missing: "+p)
    if config["source_mode"]=="generated":
        notes.append("generated site: configured build modes run in an isolated checkout; existing browser jobs remain mandatory")
    return {"guard_version":VERSION,"site":site,"root":root or ".","source_mode":config["source_mode"],"analytics_mode":config["analytics_mode"],"base_files":len(old),"head_files":len(new),"changed_public_files":len(changed),"removed_files":deleted,"errors":errors,"notes":notes}

def rebuild(config,head):
    root,_=norm_config(config)
    if config["source_mode"]=="static":return {"mode":"static","result":"output is the source"}
    commands=config.get("build_commands")
    if not commands or any(not isinstance(c,list) or not c or any(not isinstance(x,str) for x in c) for c in commands):
        raise ValueError("generated site requires explicit build_commands")
    exclude=config.get("exclude",[])
    def snapshot(work):
        out=work/root if root else work
        entries={}
        for f in out.rglob("*"):
            if not f.is_file() or f.is_symlink():continue
            rel=f.relative_to(work).as_posix()
            if ".git" in f.relative_to(work).parts:continue
            entries[rel]=hashlib.sha256(f.read_bytes()).hexdigest() if f.suffix.lower() in PROTECTED else ""
        return public_paths(entries,root,exclude)
    with tempfile.TemporaryDirectory(prefix="mina-rebuild-") as tmp:
        work=Path(tmp)/"checkout"
        subprocess.run(["git","worktree","add","--detach",str(work),head],check=True)
        try:
            before=snapshot(work)
            for argv in commands+commands:
                subprocess.run(argv,cwd=work,check=True,timeout=1800)
                after=snapshot(work)
                if before!=after:
                    lost=sorted(before.keys()-after.keys());added=sorted(after.keys()-before.keys())
                    modified=sorted(k for k in before.keys()&after.keys() if before[k]!=after[k])
                    raise ValueError(f"non-reproducible build: removed={lost[:20]} added={added[:20]} changed={modified[:20]}")
        finally:
            subprocess.run(["git","worktree","remove","--force",str(work)],check=True)
    return {"mode":"generated","result":"all configured build modes byte-identical twice"}

def self_test():
    config={"public_root":"docs","site_url":"https://example.org/demo/","source_mode":"static","analytics_mode":"search-only","required_files":["index.html","sitemap.xml"],"required_repo_files":[]}
    data={"docs/index.html":b'<link rel="canonical" href="https://example.org/demo/"><img src="x.jpg">',"docs/x.jpg":b"x","docs/sitemap.xml":b'<urlset><url><loc>https://example.org/demo/</loc></url></urlset>'}
    def hashes(d):return {k:hashlib.sha256(v).hexdigest() for k,v in d.items()}
    def check(d):return compare(config,hashes(data),hashes(d),lambda ref,p:(data if ref=="base" else d)[p])
    assert not check(data)["errors"]
    trials=[{k:v for k,v in data.items() if k!="docs/x.jpg"}, dict(data,**{"docs/index.html":data["docs/index.html"]+b'<meta name="robots" content="noindex">'}),dict(data,**{"docs/index.html":data["docs/index.html"]+b'<img src="broken.jpg">'}),dict(data,**{"docs/index.html":data["docs/index.html"]+b'<script>gtag("x")</script>'}),dict(data,**{"docs/sitemap.xml":b'<urlset><url><loc>https://example.org/demo/new</loc></url></urlset>'})]
    assert all(check(t)["errors"] for t in trials)
    assert not check(dict(data,**{"docs/new.html":b'<p>new</p>'}))["errors"]
    print("MINA guard self-test PASS: removal, noindex, missing asset, analytics, sitemap loss and additive publication")

def main():
    p=argparse.ArgumentParser();p.add_argument("--base");p.add_argument("--head",default="HEAD");p.add_argument("--config",default=".mina/publication.json");p.add_argument("--report",default="/tmp/mina-publication-report.json");p.add_argument("--self-test",action="store_true");args=p.parse_args()
    if args.self_test:self_test();return
    assert args.base and re.fullmatch(r"[0-9a-fA-F]{40}",args.base) and int(args.base,16),"exact nonzero base commit required"
    old,new=files(args.base),files(args.head)
    config=json.loads(blob(args.head,args.config))
    # Prevent silently weakening an existing contract. Changes require a separately reviewed migration.
    if args.config in old and blob(args.base,args.config)!=blob(args.head,args.config):
        raise SystemExit("publication contract changed; review and migrate the contract separately before content changes")
    out=compare(config,old,new,lambda ref,path:blob(args.base if ref=="base" else args.head,path))
    try:
        out["rebuild"]=rebuild(config,args.head)
    except (ValueError,subprocess.SubprocessError) as e:
        out["errors"].append("rebuild failed: "+str(e))
    out.update(base_commit=run("git","rev-parse",args.base).decode().strip(),head_commit=run("git","rev-parse",args.head).decode().strip())
    Path(args.report).write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(out,ensure_ascii=False,indent=2));raise SystemExit(bool(out["errors"]))

if __name__=="__main__":main()
