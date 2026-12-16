import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildPublishedAnnals, contentDigest, validatePublicTextEntry } from '../scripts/annals/ApprovedRenderer.mjs';
import { recipeIntroduction, editorialHtml, EDITORIAL_NOTICE } from '../scripts/annals/EditorialDisplay.mjs';
import History from '../scripts/annals/HistoryCore.js';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');

test('Annals archive is discoverable and matches the approved public index', () => {
  const data = JSON.parse(read('../data/annals-approved.json'));
  const history = JSON.parse(read('../data/club-history.json'));
  const annals = read('../annals.html');
  assert.equal(data.schemaVersion, 1);
  assert.ok(Array.isArray(data.entries));
  assert.ok(Array.isArray(data.approvals));
  assert.equal(data.entries.length, data.approvals.length);
  assert.equal(new Set(data.entries.map(entry => entry.id)).size, data.entries.length);
  assert.equal(new Set(data.approvals.map(approval => approval.entryId)).size, data.approvals.length);
  for (const entry of data.entries) {
    validatePublicTextEntry(entry);
    const approval = data.approvals.find(item => item.entryId === entry.id);
    assert.ok(approval, 'Every indexed entry has its matching public attestation');
    assert.equal(approval.contentSha256, contentDigest(entry));
    assert.equal(approval.consents.publication, true);
  }
  const renderedIds = [...annals.matchAll(/<article class="annal-entry[^"\n]*" id="([^"]+)"/g)].map(match => match[1]);
  const relocated=(history.annalsRelocations||[]).filter(row=>data.entries.some(e=>e.id===row.entryId));
  const retired=(history.christischAnnalsRetired?Object.keys(History.christischArchive):[])
    .concat(relocated.map(row=>row.entryId));
  for(const row of relocated){
    const linked=history.observances.find(o=>o.id===row.target)?.passages.some(p=>
      p.sources.some(s=>s.kind==='annal'&&s.entryId===row.entryId&&s.digest===row.digest));
    if(linked)assert.ok(annals.includes('<p id="'+row.entryId+'"><a href="history.html#'+row.target+'">'));
  }
  const visible = data.entries.filter(entry=>!retired.includes(entry.id));
  assert.deepEqual(renderedIds.sort(), visible.map(entry => entry.id).sort());
  for (const id of retired) assert.ok(annals.includes('<p id="'+id+'">'));
  assert.match(annals, /The Annals of Stammtisch/);
  assert.match(annals, /Members only\./);
  assert.match(annals, /Members: contribute/);
  assert.match(annals, /six authenticated Club members/);
  assert.match(annals, /Eligible text may be published anonymously after screening/);
  assert.match(annals, /Quotation publication requires the actual speaker and applicable rights to be supported/);
  assert.match(annals, /authenticated members may propose changes by email/);
  assert.doesNotMatch(annals, /from all quarters|Contribute to the Annals|Stories and memories welcome by email/);
  assert.match(annals, /authenticated Club member address/);
  if (visible.length === 0 && !retired.length) {
    assert.match(annals, /The record awaits an approved contribution/);
    assert.doesNotMatch(annals, /class="annal-collections"|class="annal-collection"/);
  } else {
    assert.doesNotMatch(annals, /The record awaits an approved contribution/);
    for (const category of new Set(visible.map(entry => entry.category))) {
      assert.ok(annals.includes('id="collection-' + category.replaceAll('_', '-') + '"'));
    }
  }
  assert.doesNotMatch(annals, /No approved entries in this collection yet/);
  assert.match(annals, /mailto:annals@stammtischbrewery\.com/);
  assert.doesNotMatch(annals, /Only verified material approved for public use|A submission is considered privately/);
  assert.doesNotMatch(annals, /sample-cocktail|example\.test/i);
  const home = read('../index.html');
  const assembly = read('../location.html');
  assert.match(home, /href="annals\.html"/);
  assert.match(home, /annals-teaser-title/);
  assert.match(assembly, /href="annals\.html"/);
  assert.match(annals, /href="annals\.html" aria-current="page"/);
});

test('an empty approved archive retains the empty state without invented collections', () => {
  const { html } = buildPublishedAnnals([], [], 'invented-empty-archive-test-secret');
  assert.match(html, /The record awaits an approved contribution/);
  assert.doesNotMatch(html, /class="annal-collections"|class="annal-collection"|class="annal-entry/);
  assert.doesNotMatch(html, /<h2[^>]*>(?:The Cocktail Register|The Register of Remarks|Monthly Proceedings|Annual Assemblies|Club History|Club Artefacts)<\/h2>/);
  assert.match(html, /The Editorial Committee reserves the right/);
});


test('published cocktails show their description once while each recorded ingredient and step stays in its proper section',()=>{
  const data=JSON.parse(read('../data/annals-approved.json'));
  const html=read('../annals.html');
  for(const entry of data.entries.filter(e=>e.category==='cocktail')){
    const intro=recipeIntroduction(entry);
    const section=html.split('id="'+entry.id+'"')[1]?.split('</article>')[0]||'';
    const overview=section.split('<div class="annal-recipe">')[0];
    assert.ok(overview.startsWith(' data-annals-category="cocktail"'));
    if (intro) {
      const tag='<p class="annal-summary">'+editorialHtml(intro)+'</p>';
      assert.equal(overview.split(tag).length-1,1,'Published description matches safe display source');
    } else {
      assert.doesNotMatch(overview,/<p class="annal-summary">/,'No title-only or recipe-only preamble');
    }
    assert.ok(section.includes('<h4>Preparation</h4>'));
    for(const step of entry.recipe.steps){
      assert.equal(section.split('<li>'+step+'</li>').length-1,1,'Each preparation step is rendered once');
    }
    assert.doesNotMatch(intro,/Instructions\s*[-:]|\*\b(?:Combine|Shake|Strain|Garnish)\b/);
    assert.doesNotMatch(section.split('<div class="annal-recipe">')[0],/Instructions\s*[-:]|<li>.*(?:Shake|Strain|Garnish)/);
    assert.equal(data.approvals.find(a=>a.entryId===entry.id)?.contentSha256,contentDigest(entry),'Presentation does not mutate signed material');
  }
});

test('recipe section headings suppress a repeated title and wrapped instructions without losing real prose', () => {
  const entry = {
    title: 'Fictional example',
    category: 'cocktail',
    recipe: { drinkIngredients: ['1 oz amber syrup'], syrupIngredients: [], steps: ['Shake. Use firm ice.'] },
  };
  const body = 'Ingredients.\n  - 1 oz amber\n    syrup\nPreparation Steps\n  - Shake. Use firm ice.';
  assert.equal(recipeIntroduction({...entry, summary: entry.title + '\n\n' + body}), '');
  assert.equal(recipeIntroduction({...entry, summary: body}), '');
  assert.equal(recipeIntroduction({...entry, summary: 'I served this chilled.\n\n' + body}), 'I served this chilled.');
  assert.equal(recipeIntroduction({...entry, summary: 'Preparation Steps\n  - Shake. Use firm ice.'}), '');
});

test('signed-source-safe editorial language uses approved visible euphemisms without hidden redaction bars',()=>{
 const example=editorialHtml('The [expletive] <account> and [POOP].');
 assert.equal(example,'The [EXPLETIVE] &lt;account&gt; and [POOP].');
 assert.doesNotMatch(example,/annal-redaction|<span/i);
 const annals=read('../annals.html'),history=read('../history.html');
 assert.ok(annals.includes(EDITORIAL_NOTICE),'archive notice must match shared renderer');
 assert.doesNotMatch(annals+history,/annal-redaction|black redaction bars/i);
 const page=buildPublishedAnnals([],[],'',undefined).html;
 assert.ok(page.includes(EDITORIAL_NOTICE),'republication retains approved notice');
 assert.doesNotMatch(page,/annal-redaction/,'no hidden redaction scaffolding reintroduced');
});
