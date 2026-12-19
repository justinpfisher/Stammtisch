import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHmac} from 'node:crypto';
import display from '../scripts/annals/PublicDisplay.js';
import History from '../scripts/annals/HistoryCore.js';
import {applyHistoryRevision,HISTORY_DESTINATIONS_MODE,HISTORY_MODE,historyDigest,renderHistory} from '../scripts/annals/HistoryPublisher.mjs';
import {subtractStaleHistory} from '../scripts/annals/BoundHistory.mjs';
import {buildPublishedAnnals,contentDigest} from '../scripts/annals/ApprovedRenderer.mjs';

const read = path => readFileSync(new URL('../'+path, import.meta.url), 'utf8');
const current = JSON.parse(read('tests/fixtures/club-history-revision-3.json'));
const time = new Date('2026-12-10T11:00:00.000Z');
const secret = 'fictional-club-observances-test-signing-key';
const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value==='object'
  ? Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])])) : value;
const sign = value => createHmac('sha256',secret).update(JSON.stringify(canonical(value))).digest('hex');
const firstEdition = () => ({...current,...History.openingObservances(current,historyDigest),
  schemaVersion:3,revision:4,updatedAt:time.toISOString(),christischAnnalsRetired:false});
function eventFor(prior,document,mode=HISTORY_DESTINATIONS_MODE,attestations) {
  const approval = {mode,previousDigest:historyDigest(prior),contentSha256:historyDigest(document),issuedAt:document.updatedAt,
    ...(attestations?{attestations}:{})};
  return {action:'annals-history-revision',client_payload:{document,approval:{...approval,signature:sign({document,approval})}}};
}
function apply(prior,event) {
  return applyHistoryRevision({current:prior,event,secret,enabled:true,now:time});
}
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
  const checkedIn = JSON.parse(read('data/club-history.json'));
  assert.equal(renderHistory(checkedIn)+'\n',read('history.html').replaceAll('\r\n','\n'));
});

test('opening copy preserves signed passages and distributes the two exact public sources', () => {
  const opening = History.openingObservances(current,historyDigest);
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
    assert.equal(s.digest,History.christischArchive[s.entryId]);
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

test('signed schema transition requires exact opening, then a separate retirement-only successor', () => {
  const opening = firstEdition();
  const retire = {...opening,revision:5,christischAnnalsRetired:true};
  assert.equal(apply(current,eventFor(current,opening)),opening);
  assert.throws(()=>apply(current,eventFor(current,opening,HISTORY_MODE)),/Stale or altered/);
  const early = {...opening,christischAnnalsRetired:true};
  assert.throws(()=>apply(current,eventFor(current,early)),/approved treatments/);
  const altered = structuredClone(opening);
  altered.observances[3].passages[0].text = 'A different opening was proposed.';
  assert.throws(()=>apply(current,eventFor(current,altered)),/approved treatments/);
  assert.equal(apply(opening,eventFor(opening,retire)),retire);
  const hiddenChange = {...retire,observances:retire.observances.slice(1)};
  assert.throws(()=>apply(opening,eventFor(opening,hiddenChange)),/exact earlier published/);
  const restore = {...retire,revision:6,christischAnnalsRetired:false};
  assert.throws(()=>apply(retire,eventFor(retire,restore)),/exact earlier published/);
  const old = {...current,revision:5,updatedAt:time.toISOString()};
  assert.throws(()=>apply(opening,eventFor(opening,old,HISTORY_MODE)),/downgrade/);
});

test('retirement keeps both signed records and replaces only their card markup', () => {
  const opening = firstEdition();
  const archiveIds = Object.keys(History.christischArchive);
  const entries = [
    ...archiveIds.map((id,index)=>({id,category:'club_history',title:'Fictional archive card '+(index+1)})),
    {id:'annal-'+'2'.repeat(24),category:'miscellany',title:'Fictional unrelated card'}
  ].map(entry=>({...entry,summary:'Fictional test entry.',year:2026,dateLabel:'',sortDate:'',credit:'anonymous',
    quoteVerbatim:'',recipe:{drinkIngredients:[],syrupIngredients:[],steps:[]}}));
  const approvals = entries.map(entry=>{
    const approval = {entryId:entry.id,approvedAt:time.toISOString(),contentSha256:contentDigest(entry),
      consents:{publication:true,quotePublication:false,recipeVerified:false,namedAttribution:false,photoPublication:false}};
    return {...approval,signature:sign({entry,approval})};
  });
  const saved = JSON.stringify({entries,approvals});
  const before = buildPublishedAnnals(entries,approvals,secret,opening).html;
  assert.match(before,/Fictional archive card 1/);
  assert.match(before,/Fictional archive card 2/);
  const after = buildPublishedAnnals(entries,approvals,secret,
    {...opening,revision:5,christischAnnalsRetired:true}).html;
  assert.equal(JSON.stringify({entries,approvals}),saved);
  assert.doesNotMatch(after,/Fictional archive card|Archival Records|collection-club-history/);
  assert.match(after,/Fictional unrelated card/);
  for (const id of archiveIds) {
    assert.ok(after.includes('<p id="'+id+'"><a href="history.html#christisch">Christisch in Club Observances</a></p>'));
  }
  const invalid = [{...approvals[0],signature:'0'.repeat(64)},...approvals.slice(1)];
  assert.throws(()=>buildPublishedAnnals(entries,invalid,secret,
    {...opening,revision:5,christischAnnalsRetired:true}),/Missing authenticated exact-content approval/);
});

test('signed Annals withdrawal removes only the treatment passages that lost support', () => {
  const before = {...firstEdition(),christischAnnalsRetired:true};
  const [november,december] = Object.keys(History.christischArchive);
  const next = subtractStaleHistory(before,[{id:december}],
    [{entryId:december,contentSha256:History.christischArchive[december]}],time);
  assert.equal(next.christischAnnalsRetired,true);
  assert.deepEqual(next.observances.find(o=>o.id==='christisch').passages.map(p=>p.id),['exchange']);
  assert.deepEqual(next.chapters.find(c=>c.id==='traditions').passages.map(p=>p.id),['opening-1']);
  assert.equal(next.chapters[0],before.chapters[0]);
  assert.doesNotMatch(renderHistory(next),new RegExp(november));
  assert.equal(subtractStaleHistory(next,[{id:december}],[{entryId:december,
    contentSha256:History.christischArchive[december]}],time),next);
});

test('the hosted signer rejects missing, substituted and unrelated source-only scopes',()=>{
  const prior={...firstEdition(),revision:5,christischAnnalsRetired:true};
  const next=structuredClone(prior);
  next.revision++;
  const fingerprint='b'.repeat(64), scope={action:'integrate',destination:'history',target:'traditions',
    passage:'source-fictional',fingerprint};
  next.chapters.find(c=>c.id==='traditions').passages.push({
    id:scope.passage,text:'In one account, the company assembled before supper.',sources:[{kind:'attested',fingerprint}]
  });
  const release=(edition,scopes)=>apply(prior,eventFor(prior,edition,HISTORY_DESTINATIONS_MODE,scopes));
  assert.equal(release(next,[scope]),next);
  assert.throws(()=>release(next),/Mismatched source attestation scope/);
  assert.throws(()=>release(next,[{...scope,target:'origins'}]),/Mismatched source attestation scope/);
  assert.throws(()=>release(next,[scope,scope]),/Mismatched source attestation scope/);
  const unrelated=structuredClone(next);
  unrelated.chapters[0].passages[0].text+=' A different claim.';
  assert.throws(()=>release(unrelated,[scope]),/change unrelated content/);
});

test('the Assembly relocation binds the exact proposal and keeps its share fragment without an Annals card',()=>{
  const prior={...firstEdition(),revision:5,christischAnnalsRetired:true};
  const item=History.assemblyProposal;
  const document={...prior,revision:6,annalsRelocations:[item]};
  assert.equal(apply(prior,eventFor(prior,document)),document);
  const swapped={...document,annalsRelocations:[{...item,digest:'d'.repeat(64)}]};
  assert.throws(()=>apply(prior,eventFor(prior,swapped)),/previously published Observance/);
  // Public archived text is available here. Its existing digest stays pinned,
  // while this offline renderer run uses a fictional approval key.
  const publicArchive=JSON.parse(read('data/annals-approved.json'));
  const entry=publicArchive.entries.find(row=>row.id===item.entryId);
  assert.equal(contentDigest(entry),item.digest);
  const {signature,...approval}=publicArchive.approvals.find(row=>row.entryId===item.entryId);
  const archive=[entry], receipts=[{...approval,signature:sign({entry,approval})}];
  const original=JSON.stringify({archive,receipts});
  const before=buildPublishedAnnals(archive,receipts,secret,prior).html;
  const after=buildPublishedAnnals(archive,receipts,secret,document).html;
  assert.ok(before.includes('<article class="annal-entry" id="'+item.entryId+'"'));
  assert.ok(!after.includes('<article class="annal-entry" id="'+item.entryId+'"'));
  const corrected={...entry,title:'Corrected fictional proposal'};
  const changed={...approval,contentSha256:contentDigest(corrected)};
  const rendered=buildPublishedAnnals([corrected],[{...changed,signature:sign({entry:corrected,approval:changed})}],secret,document);
  assert.match(rendered.html,/Corrected fictional proposal/);
  assert.ok(after.includes('<p id="'+item.entryId+'"><a href="location.html#assembly-plan">'));
  assert.equal(JSON.stringify({archive,receipts}),original);
});
