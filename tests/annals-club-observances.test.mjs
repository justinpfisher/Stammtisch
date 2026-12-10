import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import display from '../scripts/annals/PublicDisplay.js';
import History from '../scripts/annals/HistoryCore.js';
import {historyDigest,renderHistory} from '../scripts/annals/HistoryPublisher.mjs';

const read = path => readFileSync(new URL('../'+path, import.meta.url), 'utf8');
const current = JSON.parse(read('data/club-history.json'));
const fixtures = [
  ['monthly-observance', 'The Monthly Stammtisch', 'Third Friday'],
  ['assembly-observance', 'Annual Gentlemen’s Assembly', 'Annual'],
  ['celebration-of-life-observance', 'Celebration of Life', 'Throughout the year'],
  ['christisch', 'Christisch', 'December']
].map(([id,heading,cadence]) => ({id,heading,cadence,passages:[{
  id:'fixture',text:'The company met to exchange articles from its own cupboards.',
  sources:[{kind:'attested',fingerprint:'f'.repeat(64)}]
}]}));

test('predecessor regenerates the checked-in signed page exactly', () => {
  assert.equal(renderHistory(current)+'\n',read('history.html').replaceAll('\r\n','\n'));
});

test('opening copy preserves signed passages and distributes the two exact public sources', () => {
  const opening = History.openingObservances(current,historyDigest);
  const archive = JSON.parse(read('data/annals-approved.json'));
  const christisch = opening.observances.find(o=>o.id==='christisch');
  const traditions = opening.chapters.find(c=>c.id==='traditions');
  assert.equal(traditions.passages.length,2);
  const [retained,addition] = traditions.passages;
  assert.equal(retained,current.chapters.find(c=>c.id==='traditions').passages[0]);
  for (const chapter of opening.chapters.filter(c=>c.id!=='traditions')) {
    assert.equal(chapter,current.chapters.find(c=>c.id===chapter.id));
  }
  const sources = christisch.passages.flatMap(p=>p.sources);
  const november = 'annal-f463f9566e3d9c3fe09465de';
  const december = 'annal-a06c2f00b4c2f22b0c5e0eac';
  assert.deepEqual([...new Set(sources.map(s=>s.entryId))],[november,december]);
  assert.deepEqual(addition.sources.map(s=>s.entryId),[november]);
  for (const s of [...sources,...addition.sources]) {
    const exact = archive.approvals.find(a=>a.entryId===s.entryId);
    assert.equal(s.digest,exact.contentSha256);
    assert.equal(s.portrait,null);
  }
  const html = display.historyPage({...current,...opening,schemaVersion:3,revision:4});
  const story = html.match(/<div class="history-story">(.*?)<\/div>/)[1];
  const paragraphs = [...story.matchAll(/<p>(.*?)<\/p>/g)].map(p=>p[1]);
  assert.equal(paragraphs.length,3);
  assert.match(paragraphs[2],/Among the customs that took hold is Christisch/);
  assert.match(paragraphs[2],/The cottage weekend itself came, in time/);
  assert.match(html,/The permitted expenditure is precisely \$0\.00\./);
  assert.throws(()=>History.openingObservances({...current,updatedAt:'2026-12-10T00:00:00Z'},historyDigest),
    /exact signed History revision 3/);
});

test('combined page has one heading, a keyboard jump and stable legacy anchors', () => {
  const html = display.historyPage({...current,schemaVersion:3,revision:4,observances:fixtures});
  assert.deepEqual([...html.matchAll(/<h1>([^<]+)<\/h1>/g)].map(match=>match[1]),['Club Observances']);
  assert.equal([...html.matchAll(/href="history.html" aria-current="page">Club Observances/g)].length,3);
  assert.match(html,/<a class="skip-link" href="#main">Skip to content<\/a>/);
  assert.match(html,/<a class="observance-link" href="#club-history">Jump to Club History<\/a>/);
  assert.match(html,/<h2 id="club-history" tabindex="-1">Club History<\/h2>/);
  assert.ok(html.indexOf('id="christisch"')<html.indexOf('id="club-history"'));
  const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(match=>match[1]);
  assert.equal(new Set(ids).size,ids.length);
  for (const {id} of fixtures) assert.ok(ids.includes(id));
  for (const {id,passages} of current.chapters) {
    assert.ok(ids.includes('chapter-'+id));
    for (const passage of passages) assert.ok(ids.includes('history-'+id+'-'+passage.id));
  }
  for (const url of ['index.html#monthly-stammtisch','location.html','celebration.html']) {
    assert.ok(html.includes('<a class="observance-link" href="'+url+'">'));
  }
  assert.match(html,/<details class="history-notes"><summary>Sources and revision history/);
  assert.equal([...html.matchAll(/assets\/members\/annals\//g)].length,6);
  assert.doesNotMatch(html,/f{64}|attested|archival records/i);
});

test('observance prose is escaped and source fields cannot supply links or image attributes', () => {
  const observance = {
    ...fixtures[0],id:'fixture-observance',heading:'A < B',cadence:'A & B',
    href:'https://example.invalid/private',
    passages:[{text:'<em>Verbatim text</em>',sources:[{label:'PRIVATE SOURCE'}]}]
  };
  const html = display.historyPage({...current,schemaVersion:3,revision:4,observances:[observance]});
  assert.match(html,/<h2>A &lt; B<\/h2>/);
  assert.match(html,/<p class="observance-cadence">A &amp; B<\/p>/);
  assert.match(html,/<p>&lt;em&gt;Verbatim text&lt;\/em&gt;<\/p>/);
  assert.doesNotMatch(html,/example\.invalid|PRIVATE SOURCE/);
});
