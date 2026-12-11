// Usage: node scripts/sync-comic-links.mjs <bpc-site checkout> <bpc-media checkout>
// Uses the published route map. Does not fetch, modify media files, or deploy.
import assert from 'node:assert/strict';
import { promises as fs } from 'node:fs';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';
const [comicDir, videoDir] = process.argv.slice(2);
if (!comicDir || !videoDir) throw new Error('Pass the bpc-site and bpc-media paths');
const media = resolve(videoDir), site = resolve(comicDir);
const {publicPages: {journeys, episodes}} = await import(pathToFileURL(join(site, 'data/public-pages.mjs')));
const app = await fs.readFile(join(site, 'app.mjs'), 'utf8');
const releaseState = app.match(/const releasedBeforeEdit = \[(.*?)\]\.includes\(id\)/);
assert.ok(releaseState, 'Check movie revision flags in the current comic app before syncing');
const archived = new Set([...releaseState[1].matchAll(/['"]([a-z0-9-]+)['"]/g)].map(m => m[1]));
assert.ok(archived.size > 0 && [...archived].every(id => journeys.includes(id)), 'Invalid version flags');
const base = 'https://djnaoyaman.github.io/bpc-site/';
const link = (kind, id) => {
  if (kind === 'read' && Object.hasOwn(episodes,id)) return base+'journeys/'+episodes[id]+'/'+id+'/';
  if (kind === 'explore?country=' && journeys.includes(id)) return base+'journeys/'+id+'/';
  throw new Error('No canonical route for '+kind+' '+id);
};
const version = '<p class="lede film-edition-note"><strong>通し動画は改稿前の版です。</strong>追加した台詞と地の文は、漫画の各話で読めます。</p>';
const changes=[];
let count=0;
for (const file of ['index.html',...(await fs.readdir(join(media,'watch'))).filter(x => x.endsWith('.html')).sort().map(x => 'watch/'+x)]) {
  const name=join(media,file), old=await fs.readFile(name,'utf8');
  let html=old.replace(/https:\/\/djnaoyaman\.github\.io\/bpc-site\/#\/(read\/|explore\?country=)([a-z0-9-]+)(?=["'])/g,(_,kind,id)=>{
    count++;
    return link(kind==='read/'?'read':kind,id);
  });
  if (html.includes(base+'#/')) throw new Error('Unmapped legacy link in '+file);
  if (file.startsWith('watch/')) {
    const chapter=file.slice(6,-5);
    assert.ok(journeys.includes(chapter),'Unexpected watch route '+chapter);
    html=html.replace(' '+version+'\n','');
    if(archived.has(chapter)) {
      const target=' <figure class="player">';
      assert.equal(html.split(target).length,2);
      html=html.replace(target,' '+version+'\n'+target);
    }
  }
  if (old!==html) changes.push({name,html});
}
await Promise.all(changes.map(({name,html}) => fs.writeFile(name, html)));
console.log(JSON.stringify({updatedFiles:changes.length,convertedLinks:count,archived:[...archived]}));
