/* Shared pure public display. No source evidence, authentication, I/O or AI. */
var AnnalsPublicDisplay = (function () {
'use strict';
function escapeHtml(value) { return String(value == null ? '' : value).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];}); }
/* Display-only transformations. Never change signed records or private evidence. */

const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
var EDITORIAL_NOTICE = 'The Editorial Committee reserves the right to replace particularly spirited language with conspicuous euphemisms. Historical accuracy is otherwise maintained. The Editorial Committee is actually just AI we tried to train.';

function displayDate(label) {
  const match = /^Submitted (\d{4})-(0[1-9]|1[0-2])$/.exec(label);
  return match ? `Submitted ${MONTHS[Number(match[2]) - 1]} ${match[1]}` : label;
}

function editorialHtml(value) {
  // Approved conspicuous euphemisms stay visible and screen-reader readable.
  // Escape first; signed quotations and source evidence remain unchanged.
  return escapeHtml(value).replace(/\[expletive\]/gi,'[EXPLETIVE]');
}

// Retain complete source sentences/clauses only. Never manufacture an intro
// by deleting ingredient phrases from the middle of a source sentence.
function recipeIntroduction(entry) {
  const recipe = entry.recipe;
  if (entry.category !== 'cocktail' || !recipe ||
      ![...recipe.drinkIngredients,...recipe.syrupIngredients,...recipe.steps].length) return entry.summary;
  // A contributed email may include full Ingredients / Instructions sections
  // verbatim. Those are already rendered from the separately signed recipe
  // arrays below the introductory paragraph. Do not repeat them as prose.
  // Recognise only a full-line section heading; never cut a sentence merely
  // because it mentions the words "ingredients" or "instructions".
  const sectionHeading = /(?:^|\r?\n)[ \t]*(?:ingredients|instructions|preparation(?: steps)?|method|homemade syrup)[ \t]*[.:]?[ \t]*(?=\r?\n|$)/i;
  const firstHeading = sectionHeading.exec(entry.summary);
  if (firstHeading) {
    const intro = entry.summary.slice(0,firstHeading.index)
      .trim().replace(/\*([^*\n]+)\*/g,'$1').replace(/\s+/g,' ');
    // The article header already renders the title. A title-only prefix
    // is not a separate description, and the structured recipe comes below.
    return intro.toLowerCase() === entry.title.toLowerCase().replace(/\s+/g,' ').trim() ? '' : intro;
  }
  const normalize = value => value.toLowerCase().replace(/\s+/g,' ').trim().replace(/[.;:]$/,'');
  const recorded = [...recipe.drinkIngredients,...recipe.syrupIngredients,...recipe.steps];
  const exact = recorded.map(normalize);
  const quantity = /(?:\d|[¼½¾])\s*(?:oz|ml|cl|g|cups?|tbsp|tsp|dash|parts?|ounces?)\b/i;
  const method = /^(?:stir|shake|strain|garnish|mix|pour|blend|muddle|simmer|boil|add|combine|chill|serve|heat|steep)\b/i;
  const instructions = recorded.filter(line => quantity.test(line) || method.test(line)).map(normalize);
  return entry.summary.split(/\r?\n|(?<=[.!?])\s+(?=[A-Z0-9¼½¾])|;\s*/).map(part => {
    const original = part.trim().replace(/^(?:ingredients|homemade syrup|syrup|preparation|method|recipe)\s*:\s*/i,'');
    const normal = normalize(original);
    if (!/[A-Za-z]{3}/.test(original) || exact.includes(normal) ||
        /^(?:ingredients|homemade syrup|syrup|preparation|method|recipe|and|then|with|plus|the drink|for the syrup)[\s,.!:]*$/i.test(original) ||
        quantity.test(original) || method.test(original) || instructions.some(line => normal.includes(line))) return '';
    return original;
  }).filter(Boolean).join(' ');
}

/* The same static chrome serves every public page and publisher-generated page.
 * Accessible without JavaScript; active state is display-only, not an authority.
 */
const SITE_LINKS = Object.freeze([
  ['monthly', 'index.html#monthly-stammtisch', 'Monthly Stammtisch'],
  ['club', 'index.html#the-club', 'The Club'],
  ['annals', 'annals.html', 'The Annals'],
  ['history', 'history.html', 'Club History'],
  ['col', 'celebration.html', 'Celebration of Life'],
  ['assembly', 'location.html', 'Annual Assembly']
]);
function siteLabel(id, label, observances) {
  return id === 'history' && observances ? 'Club Observances' : label;
}
function siteNav(section, name, nested, observances) {
  const active = section === 'home' ? 'monthly' :
    section === 'annals-sub' ? 'annals' :
    section === 'col-sub' ? 'col' : section;
  const current = nested ? 'location' : 'page';
  return '<nav class="site-nav" aria-label="' + name + '">' +
    SITE_LINKS.map(([id, href, label]) =>
      '<a href="' + href + '"' +
      (id === active && id !== 'club' ? ' aria-current="' + current + '"' : '') +
      '>' + siteLabel(id, label, observances) + '</a>').join('') + '</nav>';
}
function siteHeader(section, observances) {
  const nested = section === 'annals-sub' || section === 'col-sub';
  return '<header class="site-header"><div class="shell header-inner">' +
    '<a class="wordmark" href="index.html" aria-label="Stammtisch Social Club home">' +
    '<img src="assets/crest-small.webp" width="56" height="56" alt="">' +
    '<span>Stammtisch<small>Social Club</small></span></a>' +
    siteNav(section, 'Main navigation', nested, observances) +
    '<details class="mobile-site-navigation"><summary>Menu <span aria-hidden="true">+</span></summary>' +
    siteNav(section, 'Mobile navigation', nested, observances) + '</details>' +
    '</div></header>';
}
function siteFooter(section, observances) {
  const nested = section === 'annals-sub' || section === 'col-sub';
  const active = section === 'home' ? 'monthly' :
    section === 'annals-sub' ? 'annals' :
    section === 'col-sub' ? 'col' : section;
  return '<footer class="site-footer"><div class="shell footer-inner">' +
    '<p>The Stammtisch Social Club<span>A tradition of gathering.</span></p>' +
    '<nav aria-label="Footer navigation">' +
    SITE_LINKS.map(([id,href,label]) =>
      '<a href="' + href + '"' +
      (id === active && id !== 'club' ? ' aria-current="' +
        (nested ? 'location' : 'page') + '"' : '') + '>' + siteLabel(id, label, observances) + '</a>').join('') +
    '</nav></div></footer>';
}

const HISTORY_PORTRAITS=Object.freeze({fish:'Justin',marc:'Marc',matt:'Matt',ken:'Ken',jamie:'Jamie',jerome:'Jerome'});
// Only approved public destinations are rendered. Private provenance stays in the ledger.
const HISTORY_RECORD_LINKS=Object.freeze({
  'club-record':['index.html#the-club','Club record'],
  'club-recollection':['https://github.com/justinpfisher/Stammtisch/blob/main/docs/club-context-and-history.md#how-the-club-took-shape','How the Club took shape'],
  'six-face-crest':['assets/crest.webp','The six-face crest'],
  'monthly-stammtisch':['index.html#monthly-stammtisch','Monthly Stammtisch'],
  'january-2026-notice':['https://github.com/justinpfisher/Stammtisch/blob/07131f6845e8129978dc197d11ebdef84b0b014a/client/src/pages/Home.tsx','The January 2026 notice'],
  'huntsville-assembly':['location.html','The Huntsville Assembly'],
  'remembrance-speech':['celebration.html','The remembrance speech']
});
function historySourceLink(source) {
  if (source.kind === 'annal') return '<a href="annals.html#'+escapeHtml(source.entryId)+'">'+escapeHtml(source.label)+'</a>';
  if (source.kind !== 'record' || !Object.hasOwn(HISTORY_RECORD_LINKS, source.ref)) return '';
  const [href, label] = HISTORY_RECORD_LINKS[source.ref];
  return '<a href="'+href+'">'+label+'</a>';
}
function historyChapters(document) {
  if(!document.chapters.length) return '<p class="history-pending">The Club has a history. The formal account is, for the moment, less forthcoming.</p>';
  return document.chapters.map(c => {
    const body=document.schemaVersion===2 ? c.passages.map(p=>{
      const links=p.sources.map(historySourceLink).filter(Boolean);
      return '<div class="history-passage" id="history-'+escapeHtml(c.id)+'-'+escapeHtml(p.id)+'"><p>'+editorialHtml(p.text)+'</p>'+
        (links.length?'<p class="history-sources">'+links.join(' · ')+'</p>':'')+'</div>';
    }).join('') : c.paragraphs.map(p=>'<p>'+editorialHtml(p)+'</p>').join('');
    return '<section class="history-chapter" id="chapter-'+escapeHtml(c.id)+'"><h2>'+escapeHtml(c.heading)+'</h2>'+body+'</section>';
  }).join('');
}
function historyCompany(document) {
  // The revised opening supplies this heading. Earlier signed pages render exactly as before.
  if(document.schemaVersion!==2||!document.chapters.some(c=>c.id==='origins'&&c.heading==='The name'))return '';
  return '<section class="history-company"><h2>The company</h2><img src="assets/crest.webp" alt="The Club crest with six faces" width="96" height="96" loading="lazy"></section>';
}
function historyContributorRow(document) {
  if(document.schemaVersion!==2) return '';
  const credited=new Set(document.chapters.flatMap(c=>c.passages.flatMap(p=>p.sources
    .filter(s=>s.kind==='annal'&&Object.hasOwn(HISTORY_PORTRAITS,s.portrait)).map(s=>s.portrait))));
  if(!credited.size) return '';
  return '<section class="history-contributors"><h2>Contributors to Club History</h2><ul>'+
    Object.entries(HISTORY_PORTRAITS).filter(([key])=>credited.has(key)).map(([key,name])=>
      '<li><img src="assets/members/annals/'+key+'-annals.webp" alt="" width="64" height="64" loading="lazy"><span>'+
      escapeHtml(name)+'</span></li>').join('')+'</ul></section>';
}
// The first compact edition binds this public recollection to its four opening
// passages. A subtraction from an earlier edition must still render its original layout.
function isCompactHistory(document) {
  return document.schemaVersion === 2 && document.chapters.some(chapter =>
    chapter.passages.some(passage => passage.sources.some(source =>
      source.kind === 'record' && source.ref === 'club-recollection')));
}

function continuousHistory(chapters) {
  const paragraphs = [];
  chapters.forEach((chapter, chapterIndex) => {
    chapter.passages.forEach((passage, index) => {
      const text = '<span id="history-'+escapeHtml(chapter.id)+'-'+escapeHtml(passage.id)+'">'+editorialHtml(passage.text)+'</span>';
      const anchored = index === 0 ? '<span id="chapter-'+escapeHtml(chapter.id)+'">'+text+'</span>' : text;
      // The Christisch sentence has its own source binding and shares the
      // traditions paragraph. The Assembly still ends that opening paragraph.
      const previous = chapters[chapterIndex - 1];
      if (chapter.id === 'traditions' && index === 1 && passage.id === 'christisch-v1' &&
          chapter.passages[0].id === 'opening-1') {
        paragraphs[paragraphs.length - 1] += ' '+anchored;
        return;
      }
      if (chapter.id === 'assemblies' && index === 0 && passage.id === 'opening-1' &&
          previous && previous.id === 'traditions' && previous.passages[0].id === 'opening-1' &&
          (previous.passages.length === 1 || previous.passages.length === 2 && previous.passages[1].id === 'christisch-v1')) {
        paragraphs[paragraphs.length - 1] += ' '+anchored;
      } else {
        paragraphs.push(anchored);
      }
    });
  });
  return '<div class="history-story">'+paragraphs.map(text => '<p>'+text+'</p>').join('')+'</div>';
}

function historyNotes(document) {
  const references = new Set();
  for (const chapter of document.chapters) for (const passage of chapter.passages) for (const source of passage.sources) {
    const link = historySourceLink(source);
    if (!link) continue;
    const name = source.kind === 'annal' && HISTORY_PORTRAITS[source.portrait];
    references.add(name ? link+' (contributed by '+escapeHtml(name)+')' : link);
  }
  const updated = displayDate('Submitted '+document.updatedAt.slice(0,7)).replace('Submitted', 'Updated');
  return '<details class="history-notes"><summary>Sources and revision history <span aria-hidden="true">+</span></summary>'+
    '<ul>'+Array.from(references, link => '<li>'+link+'</li>').join('')+'</ul>'+
    '<p>'+escapeHtml(updated)+' · <a href="https://github.com/justinpfisher/Stammtisch/commits/main/history.html">Revision '+document.revision+'</a></p>'+
    '<p>'+escapeHtml(EDITORIAL_NOTICE)+'</p><p><a href="mailto:annals@stammtischbrewery.com">Members: contribute a recollection or correction</a></p></details>';
}

function historyMembers(nested) {
  const members = Object.entries(HISTORY_PORTRAITS).sort((a, b) => a[1].localeCompare(b[1], 'en'));
  const heading = nested ? 'h3' : 'h2';
  return '<section class="history-members" aria-labelledby="members-heading"><'+heading+' id="members-heading">The members</'+heading+'><ul>'+
    members.map(([key, name]) => '<li><img src="assets/members/annals/'+key+'-annals.webp" alt="" width="96" height="96" loading="lazy" decoding="async"><span>'+escapeHtml(name)+'</span></li>').join('')+
    '</ul></section>';
}

const OBSERVANCE_LINKS = Object.freeze({
  'monthly-observance': ['index.html#monthly-stammtisch', 'Monthly Stammtisch'],
  'assembly-observance': ['location.html', 'Annual Assembly'],
  'celebration-of-life-observance': ['celebration.html', 'Celebration of Life']
});

const OBSERVANCE_ILLUSTRATIONS = Object.freeze({
  'monthly-observance': '<path d="M9 14h30v25H9zM14 8v12m20-12v12M9 23h30M17 31h5m4 0h5m-14 5h5"/>',
  'assembly-observance': '<path d="m5 25 19-15 19 15M11 23v17h26V23M20 40V29h8v11M34 13V8h5v9M5 40h38"/>',
  'celebration-of-life-observance': '<path d="M23 9c1 9-8 10-7 17 0 4 3 7 7 7 5 0 9-4 8-9-1-5-5-6-8-15zM16 36h16m-14 0-3 6h18l-3-6M10 18l-4-4m32 4 4-4M24 4v2"/>',
  christisch: '<path d="M8 19h32v8H8zM11 27v14h26V27M24 19v22m0-22c-9 0-14-4-10-8 4-4 8 1 10 8zm0 0c9 0 14-4 10-8-4-4-8 1-10 8z"/>'
});
const OBSERVANCE_FLOURISH = '<path d="M24 7v34M7 24h34m-29-12 24 24m0-24L12 36"/>';
function observanceIllustration(id) {
  const lines = Object.hasOwn(OBSERVANCE_ILLUSTRATIONS, id) ? OBSERVANCE_ILLUSTRATIONS[id] : OBSERVANCE_FLOURISH;
  return '<svg class="observance-illustration" viewBox="0 0 48 48" aria-hidden="true" focusable="false">'+lines+'</svg>';
}

const ASSEMBLY_BEGIN='<!-- Signed Assembly programme -->';
const ASSEMBLY_END='<!-- End signed Assembly programme -->';
const assemblyTopics=Object.freeze({
  'friday-dinner':'Friday dinner','saturday-breakfast':'Saturday breakfast',
  'saturday-dinner':'Saturday dinner','sunday-breakfast':'Sunday breakfast',
  'sous-chefs':'Sous-chefs','snacks':'Snacks','leftovers':'Leftovers',
  'programme':'Programme','presentations':'Presentations','traditions':'Traditions'
});
const assemblyTarget=id=>{
  const match=/^observance-assembly-(20\d\d|standing)-([a-z-]+)$/.exec(id);
  return match && Object.hasOwn(assemblyTopics,match[2]) ? {edition:match[1],topic:match[2]} : null;
};
function assemblyProgramme(document,year) {
  const active=new Map();
  for(const observance of document.observances||[]){
    const target=assemblyTarget(observance.id);
    if(target&&(target.edition===String(year)||target.edition==='standing'))
      active.set(target.topic,observance.passages[0].text);
  }
  const initial=Number(year)===2027;
  const chefNames=active.get('sous-chefs')||(initial?'Justin and Jerome':'');
  const meal=(key,fallback)=>'<li><strong>'+assemblyTopics[key]+'</strong> — '+escapeHtml(active.get(key)||(initial?fallback:'To be assigned'))+'</li>';
  const paras=(keys)=>keys.filter(key=>active.has(key)).map(key=>'<p>'+editorialHtml(active.get(key))+'</p>').join('');
  const other=paras(['snacks','leftovers']);
  const provisions=other?
    (active.has('snacks')?'':'<p>Snack arrangements are still to be settled.</p>')+
    (active.has('leftovers')?'':'<p>The rules of the end-of-weekend leftovers game are still to be settled.</p>')+other:
    '<p>Snack arrangements and the rules of the end-of-weekend leftovers game are still to be settled.</p>';
  const presentations=active.get('presentations')||
    'Members sometimes give informal presentations for the amusement of the company, often with a PowerPoint. A member may volunteer a subject or simply enjoy the proceedings. Both are customary.';
  return ASSEMBLY_BEGIN+'<details id="assembly-plan" data-assembly-edition="'+year+'" open>'+
    '<summary>The '+year+' running order <span aria-hidden="true">+</span></summary><div class="details-body">'+
    '<h3>The table</h3><ul>'+meal('friday-dinner','Matt')+meal('saturday-breakfast','Ken')+
    meal('saturday-dinner','Marc')+meal('sunday-breakfast','Jamie')+'</ul>'+
    (chefNames?'<p>'+escapeHtml(chefNames)+' are the sous-chefs, with the dinners expected to be the main occasion for their assistance.</p>':
      '<p>The sous-chefs are still to be assigned.</p>')+
    '<h3>Snacks and the cottage leftovers</h3>'+provisions+paras(['programme'])+'</div></details>'+
    '<details id="assembly-traditions" open><summary>Customs of the Assembly <span aria-hidden="true">+</span></summary>'+
    '<div class="details-body"><h3>Presentations to the company</h3><p>'+editorialHtml(presentations)+'</p>'+
    paras(['traditions'])+'</div></details>'+ASSEMBLY_END;
}
function renderAssembly(document,html) {
  const start=html.split(ASSEMBLY_BEGIN);
  const end=start.length===2?start[1].split(ASSEMBLY_END):[];
  const edition=end.length===2?/data-assembly-edition="(20\d\d)"/.exec(end[0]):null;
  if(!edition)throw new Error('Assembly template has no unique current edition');
  return start[0]+assemblyProgramme(document,Number(edition[1]))+end[1];
}
function verifiedAssemblyProgramme(document,page) {
  try{return renderAssembly(document,page)===page;}catch(error){return false;}
}
function observancesPage(observances) {
  return '<header class="observances-masthead"><h1>Club Observances</h1>'+
    '<p>Certain practices to which the Club has, over time, become accustomed.</p>'+
    '<a class="observance-link" href="#club-history">Jump to Club History</a></header><div class="observances-grid">'+
    observances.filter(observance=>!assemblyTarget(observance.id)).map(observance => {
      const link = Object.hasOwn(OBSERVANCE_LINKS, observance.id) ? OBSERVANCE_LINKS[observance.id] : null;
      return '<section class="club-observance" id="'+escapeHtml(observance.id)+'">'+observanceIllustration(observance.id)+'<h2>'+escapeHtml(observance.heading)+'</h2>'+
        '<p class="observance-cadence">'+escapeHtml(observance.cadence)+'</p><p class="observance-next" hidden>Next gathering: <time></time></p>'+
        observance.passages.map(passage => '<p>'+editorialHtml(passage.text)+'</p>').join('')+
        (link ? '<a class="observance-link" href="'+link[0]+'">'+link[1]+'</a>' : '')+'</section>';
    }).join('')+'</div>';
}

function historyPage(document) {
  const compact = isCompactHistory(document);
  const combined = document.schemaVersion === 3;
  const body = combined ? observancesPage(document.observances)+
    '<section class="observances-history" aria-labelledby="club-history"><h2 id="club-history" tabindex="-1">Club History</h2>'+
    continuousHistory(document.chapters)+historyNotes(document)+historyMembers(true)+'</section>'
    : compact
    ? '<header class="history-masthead"><h1>Club History</h1></header>'+continuousHistory(document.chapters)+historyNotes(document)+historyMembers()
    : `<a class="history-back" href="annals.html">← The Annals</a><header class="history-masthead"><p class="eyebrow">The living record</p><h1>Club History</h1><p class="history-lead">A record assembled from what the Club can substantiate. Its past is considered important enough to preserve, but not to improve by invention.</p>${document.updatedAt?'<p class="history-meta">'+escapeHtml(displayDate('Submitted '+document.updatedAt.slice(0,7)).replace('Submitted','Updated'))+'</p>':''}<p class="history-meta history-revisions">Revision ${document.revision} · <a href="https://github.com/justinpfisher/Stammtisch/commits/main/history.html">Public revision history ↗</a></p></header>${historyChapters(document)}${historyCompany(document)}${historyContributorRow(document)}<footer>${escapeHtml(EDITORIAL_NOTICE)}<p><a href="mailto:annals@stammtischbrewery.com">Members: contribute a recollection or correction</a></p></footer>`;
  return `<!doctype html><html lang="en-CA"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#193d32"><title>${combined ? 'Club Observances' : 'Club History'} | Stammtisch Social Club</title><link rel="stylesheet" href="styles.css"><link rel="stylesheet" href="history.css"><script type="module" src="observance-schedule.mjs"></script></head><body><a class="skip-link" href="#main">Skip to content</a>${siteHeader('history',combined)}<main id="main" class="shell history-reading${compact || combined ? ' history-compact' : ''}" data-history-revision="${document.revision}">${body}</main>${siteFooter('history',combined)}</body></html>`;
}
return Object.freeze({displayDate:displayDate,editorialHtml:editorialHtml,recipeIntroduction:recipeIntroduction,
  EDITORIAL_NOTICE:EDITORIAL_NOTICE,historyPage:historyPage,
  assemblyTopics:assemblyTopics,assemblyTarget:assemblyTarget,assemblyProgramme:assemblyProgramme,
  renderAssembly:renderAssembly,verifiedAssemblyProgramme:verifiedAssemblyProgramme,
  siteHeader:siteHeader,siteFooter:siteFooter});
})();
if(typeof module!=='undefined'&&module.exports)module.exports=AnnalsPublicDisplay;
