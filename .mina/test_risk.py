"""Exercise the real classifier against temporary Git trees. Does not edit the checkout."""
from pathlib import Path
import tempfile,os,subprocess
from risk import scan,git,tests

def commit(files):
    for p,content in files.items():
        path=Path(p)
        if content is None: path.unlink()
        else:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(content)
    git('add','-A'); git('commit','--quiet','-m','fixture')
    return git('rev-parse','HEAD').decode().strip()

def check():
    tests()
    config={'site_url':'https://example.org/p/','public_root':'docs','analytics_mode':'consent'}
    git('init','-q')
    git('config','user.name','Fixture'); git('config','user.email','test@example.invalid')
    page='<html><head><link rel="canonical" href="https://example.org/p/"><script src="mina-measure.js"></script></head><body><article id="one"><p>読めます。</p><img src="x.png"></article></body></html>'
    key='docs/index.html'
    base=commit({key:page,'docs/x.png':'image','docs/mina-measure.js':'void 0','docs/style.css':'body{}','docs/sitemap.xml':'<urlset><url><loc>https://example.org/p/</loc></url></urlset>'})
    typo=page.replace('読めます','読みます')
    trials=[
        ({key:typo},1,False),
        ({'docs/new/index.html':'<body><p>news</p></body>'},2,False),
        ({'docs/x.png':'replacement'},2,False),
        ({key:typo,'docs/style.css':'body{color:red}'},3,False),
        ({key:typo,'docs/mina-measure.js':'void 1'},4,False),
        ({key:page.replace('<p>','<p onclick="run()">')},3,False),
        ({'unknown.extension':'?'},4,False),
        ({key:typo,'docs/x.png':None},4,True),
        ({key:typo.replace('id="one"','id="two"')},4,True),
        ({key:typo.replace('x.png','missing.png')},4,True),
        ({key:typo.replace('</head>','<meta name="robots" content="noindex"></head>')},4,True),
        ({key:typo.replace('https://example.org/p/','https://example.org/q/')},4,True),
        ({key:typo.replace('<script src="mina-measure.js"></script>','')},4,True),
        ({key:typo.replace('<p>','<a href="lost/">link</a><p>')},4,True),
        ({'docs/sitemap.xml':'<urlset><url><loc>https://example.org/p/new/</loc></url></urlset>'},4,True)]
    for changes,level,blocked in trials:
        git('checkout','--quiet','--detach',base)
        head=commit(changes)
        result=scan(base,head,'auto',config)
        assert (result['level'],bool(result['errors']))==(level,blocked),result
    git('checkout','--quiet','--detach',base)
    Path(key).chmod(0o755)
    blocked=commit({key:typo.replace('</head>','<meta name="robots" content="noindex"></head>')})
    assert scan(base,blocked,'auto',config)['errors']
    git('checkout','--quiet','--detach',base)
    with_inline=commit({key:page.replace('</head>','<script>gtag("event")</script></head>')})
    stripped=commit({key:page})
    assert scan(with_inline,stripped,'auto',config)['errors']
    print(len(trials)+2,'Git change fixtures passed')
    git('checkout','--quiet','--detach',base)
    intro='<body><a href="read/#%E7%AB%A0">read</a></body>'
    dest='<body><h2 id="章">one</h2><a name="legacy"></a></body>'
    css='body{background:url(../x.png)}'
    start=commit({key:intro,'docs/read/index.html':dest,'docs/css/site.css':css})
    cases=[
        ({key:'<body><a href="read/#missing">link</a></body>'},True),
        ({key:'<body><a href="#missing">link</a></body>'},True),
        ({'docs/read/index.html':dest.replace('章','new')},True),
        ({key:'<body><a href="read/?q=1#legacy">link</a></body>'},False),
        ({key:'<body><a href="read/#new">go</a></body>','docs/read/index.html':dest.replace('章','new')},False),
        ({key:'<body><a href="https://other.invalid/#x">offsite</a></body>'},False),
        ({key:'<body><svg><image href="missing.svg"/></svg></body>'},True),
        ({key:'<body><svg><use xlink:href="missing.svg#icon"/></svg></body>'},True),
        ({key:'<body style="background:url(missing.png)"></body>'},True),
        ({key:'<style>p{background:url("missing.png")}</style><body>ok</body>'},True),
        ({'docs/css/site.css':'@import "missing.css";'},True),
        ({'docs/css/site.css':'p{background:url(../gone.png?v=1)}'},True),
        ({'docs/css/site.css':'p{background:url("../x.png?v=1#x")}'},False),
        ({'docs/css/site.css':'/*url(fake)*/a{content:"url(fake)";filter:url(#local);background:url(data:image/png;base64,YQ==)}'},False),
        ({'docs/css/site.css':r'p{background:url(../\78 .png)}'},False),
        ({'docs/css/site.css':'p{background:url(../bad.png)}',key:intro.replace('read</','book</')},True),
    ]
    for changes,blocked in cases:
        git('checkout','--quiet','--detach',start)
        result=scan(start,commit(changes),'auto',config)
        assert bool(result['errors'])==blocked and (not blocked or result['level']==4),(changes,result)
    git('checkout','--quiet','--detach',start)
    old=commit({'docs/css/site.css':'p{background:url(old.png)}',key:'<a href="#old">old</a>'})
    next_rev=commit({'docs/css/site.css':'p{background:url(old.png);color:blue}',key:'<a href="#old">still old</a>'})
    assert not scan(old,next_rev,'auto',config)['errors']
    worse=commit({'docs/css/site.css':'p{background:url(old.png),url(old.png)}'})
    assert scan(next_rev,worse,'auto',config)['errors']
    print(len(cases)+2,'reference regression fixtures passed')
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp); check()
