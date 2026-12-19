/* Private, source-first history ledger. No model, network, credentials or I/O.
 * Claims are exact source passages. Editorial joins are fixed and never facts.
 * New factual keys require owner review; unattended processing only corroborates
 * an unchanged, already reconciled claim. Semantic similarity is not proof.
 */
var AnnalsHistory = (function () {
  'use strict';
  // Apps Script file evaluation order is not a dependency contract.
  function editorialPolicy() {
    var value = typeof AnnalsAuto !== 'undefined' ? AnnalsAuto :
      (typeof module !== 'undefined' && module.exports ? require('./AutoCore.js') : null);
    if (!value) throw new Error('Editorial policy unavailable');
    return value;
  }
  var CHAPTERS = {origins:'Origins',gatherings:'Gathering together',assemblies:'Annual Assemblies',traditions:'Developing traditions'};
  function copy(value) { return JSON.parse(JSON.stringify(value)); }
  function empty() { return {schemaVersion:1, revision:0, claims:[], revisions:[]}; }
  function validateClaim(c) {
    if (!c || typeof c.id !== 'string' || !/^[a-f0-9]{64}$/.test(c.id) ||
        typeof c.sourceId !== 'string' || !/^[a-f0-9]{64}$/.test(c.sourceId) ||
        !Object.prototype.hasOwnProperty.call(CHAPTERS,c.chapter) ||
        typeof c.factKey !== 'string' || !/^[a-z][a-z0-9-]{2,79}$/.test(c.factKey) ||
        ['subject','excerpt'].indexOf(c.field) < 0 ||
        typeof c.statement !== 'string' || !c.statement.trim() || c.statement.length > 1200 ||
        typeof c.period !== 'string' || c.period.length > 80 ||
        (c.period && c.statement.indexOf(c.period) < 0) ||
        ['recollection','supported'].indexOf(c.status) < 0 ||
        typeof c.uncertainty !== 'string' || c.uncertainty.length > 160 ||
        typeof c.evidenceNote !== 'string' || c.evidenceNote.trim().length < 10 || c.evidenceNote.length > 1000 ||
        !Number.isSafeInteger(c.order) || c.order < 0 || c.order > 100000 ||
        typeof c.receivedAt !== 'string' || !Number.isFinite(Date.parse(c.receivedAt)) ||
        typeof c.active !== 'boolean') throw new Error('Invalid private history claim');
  }
  function claim(source, raw) {
    if (!source || source.senderAuthenticated !== true || source.aiConsentActive !== true ||
        source.autoConsentAtReceipt !== true || !source.source || !raw) throw new Error('Verified private source required');
    var s = source.source;
    var policy = editorialPolicy();
    if (s.sourceTruncated || s.subjectTruncated || s.excerptTruncated ||
        !/^[a-f0-9]{64}$/.test(raw.sourceId || '') ||
        !/^[a-f0-9]{64}$/.test(raw.id || '') || !Object.prototype.hasOwnProperty.call(CHAPTERS,raw.chapter) ||
        !/^[a-z][a-z0-9-]{2,79}$/.test(raw.factKey || '') ||
        ['subject','excerpt'].indexOf(raw.field) < 0 ||
        typeof raw.statement !== 'string' || !raw.statement.trim() || raw.statement.length > 1200 ||
        String(s[raw.field] || '').indexOf(raw.statement) < 0 ||
        !Number.isSafeInteger(raw.order) || raw.order < 0 || raw.order > 100000 ||
        typeof raw.period !== 'string' || raw.period.length > 80 ||
        (raw.period && raw.statement.indexOf(raw.period) < 0)) throw new Error('Claim must match complete original evidence');
    if (typeof raw.uncertainty !== 'string' || raw.uncertainty.length > 160 ||
        ['recollection','supported'].indexOf(raw.status) < 0 ||
        typeof raw.evidenceNote !== 'string' || raw.evidenceNote.trim().length < 10 || raw.evidenceNote.length > 1000)
      throw new Error('Private grounding and uncertainty assessment required');
    // No attribution, location or other protected field is de-identified by AI.
    if (policy.protectedRoute(s.subject,s.excerpt) !== 'annals' ||
        policy.sensitiveText(raw.statement) || /["“”«»]/.test(raw.statement) ||
        policy.sensitiveText(raw.uncertainty) || /\b(?:fictional|hypothetical|diagnostic|invented|test record)\b/i.test(raw.statement))
      throw new Error('Claim requires private reconciliation');
    var result = {id:raw.id,sourceId:raw.sourceId,field:raw.field,statement:raw.statement,
      factKey:raw.factKey,chapter:raw.chapter,period:raw.period,status:raw.status,
      uncertainty:raw.uncertainty,evidenceNote:raw.evidenceNote,order:raw.order,receivedAt:s.receivedAt,active:true};
    validateClaim(result);
    return result;
  }
  function validate(ledger) {
    if (!ledger || ledger.schemaVersion !== 1 || !Number.isSafeInteger(ledger.revision) || ledger.revision < 0 ||
        !Array.isArray(ledger.claims) || ledger.claims.length > 600 || !Array.isArray(ledger.revisions)) throw new Error('Invalid private history ledger');
    ledger.claims.forEach(validateClaim);
    if (new Set(ledger.claims.map(function(c){return c.id;})).size !== ledger.claims.length) throw new Error('Duplicate private history claim');
  }
  function propose(ledger, next) {
    validate(ledger);
    validateClaim(next);
    var same = ledger.claims.filter(function(c){return c.active && c.factKey === next.factKey;});
    if (ledger.claims.some(function(c){return c.id === next.id;})) return {kind:'duplicate',affected:[]};
    if (same.some(function(c){return c.statement !== next.statement || c.period !== next.period || c.chapter !== next.chapter ||
      c.status !== next.status || c.uncertainty !== next.uncertainty || c.order !== next.order;}))
      return {kind:'dispute',affected:Array.from(new Set(same.map(function(c){return c.chapter;}).concat([next.chapter])))};
    return {kind:same.length ? 'corroboration' : 'addition',affected:same.length ? [] : [next.chapter]};
  }
  function apply(ledger, next, ownerConfirmed, at, evidenceNote) {
    var decision = propose(ledger,next);
    if (decision.kind === 'duplicate') return {ledger:copy(ledger),decision:decision};
    if (decision.kind === 'dispute' || !ownerConfirmed && decision.kind !== 'corroboration') throw new Error('Owner reconciliation required');
    if (ownerConfirmed && (typeof evidenceNote !== 'string' || evidenceNote.trim().length < 10)) throw new Error('Private review evidence required');
    var result = copy(ledger);
    result.claims.push(copy(next));
    result.revision++;
    result.revisions.push({revision:result.revision,at:at,operation:decision.kind,claimId:next.id,
      affected:decision.affected,ownerConfirmed:ownerConfirmed === true,evidenceNote:evidenceNote || ''});
    return {ledger:result,decision:decision};
  }
  function withdraw(ledger, sourceId, at, reason) {
    validate(ledger);
    if (typeof reason !== 'string' || reason.trim().length < 10) throw new Error('Private withdrawal reason required');
    var result = copy(ledger), affected=[];
    result.claims.forEach(function(c){if(c.active && c.sourceId === sourceId){c.active=false;affected.push(c.chapter);}});
    if (!affected.length) throw new Error('No active source claims');
    result.revision++;
    result.revisions.push({revision:result.revision,at:at,operation:'withdrawal',sourceId:sourceId,reason:reason,
      affected:Array.from(new Set(affected))});
    return result;
  }
  function resolve(ledger, factKey, replacement, at, reason) {
    validate(ledger);
    if (!replacement || replacement.factKey !== factKey || typeof reason !== 'string' || reason.trim().length < 10)
      throw new Error('Owner resolution and grounded replacement required');
    if(ledger.claims.some(function(c){return c.id===replacement.id;}))throw new Error('Correction requires a new grounded claim identity');
    var result=copy(ledger);
    result.claims.forEach(function(c){if(c.factKey===factKey)c.active=false;});
    var revised=apply(result,replacement,true,at,reason).ledger;
    var record=revised.revisions[revised.revisions.length-1];
    record.operation='correction';record.reason=reason;
    record.affected=Array.from(new Set(ledger.claims.filter(function(c){return c.factKey===factKey;}).map(function(c){return c.chapter;}).concat([replacement.chapter])));
    return revised;
  }
  function chapters(ledger) {
    validate(ledger);
    var policy = editorialPolicy();
    return Object.keys(CHAPTERS).map(function(id){
      var claims=ledger.claims.filter(function(c){return c.active && c.chapter===id;})
        .sort(function(a,b){return a.order-b.order || a.factKey.localeCompare(b.factKey);});
      var seen={}, paragraphs=[];
      claims.forEach(function(c){
        // Repeated evidence strengthens the private provenance, not public bulk.
        var key=c.factKey+'\n'+c.statement;
        if(seen[key])return;seen[key]=true;
        var text=(c.status==='supported' ? '' : 'A member recalls: ')+c.statement+
          (c.uncertainty ? ' (Historical uncertainty: '+c.uncertainty+')' : '');
        paragraphs.push(policy.censor(text));
      });
      return {id:id,heading:CHAPTERS[id],paragraphs:paragraphs};
    }).filter(function(c){return c.paragraphs.length;});
  }
  // This is the exact editorial candidate. The publisher must separately verify
  // both archived approvals and same-source private custody and current rights.
  var OBSERVANCES_BASE = 'c2037e67856b2e544e4ffbed05512809c3d0b781c6cce49b9bdf6adce74b168e';
  var CHRISTISCH_ARCHIVE = Object.freeze({
    'annal-f463f9566e3d9c3fe09465de':'fbd9d1485454f5396cf59f683922069ab3632d967368e3665a784f826b62c7bd',
    'annal-a06c2f00b4c2f22b0c5e0eac':'38686f2eb6f1fad625699b943d7f257be08533e7f7458ad0aa9902f8126dea36'
  });
  function christischTreatments() {
    var [november,december] = Object.entries(CHRISTISCH_ARCHIVE).map(function(pair){
      return {kind:'annal',entryId:pair[0],digest:pair[1],label:'Supporting Annals entry',portrait:null};
    });
    return {
      observance:{id:'christisch',heading:'Christisch',cadence:'December',passages:[
        {id:'gifts',text:'Each member brings a wrapped article from his own possessions for which he has little further use, but another member might.',sources:[november,december]},
        {id:'exchange',text:'Gifts are opened in turn; a member may open a wrapped gift or take one already opened. The permitted expenditure is precisely $0.00.',sources:[december]}
      ]},
      passage:{
        id:'christisch-v1',
        text:'Among the customs that took hold is Christisch, the December exchange of possessions for which their owners have little further use.',
        sources:[november]
      }
    };
  }
  var JOY_UP = Object.freeze({
    entryId:'annal-1f29e41e95430b07ae811abd',
    digest:'2911ccf02ad34ecae0b497b45598bc11e788812b5dda04007a8cf5852908363c',
    target:'observance-tuesday-joy-up'
  });
  var ASSEMBLY_PROPOSAL = Object.freeze({
    entryId:'annal-1c793f652007db46f903fa7a',
    digest:'ef4d9104f3db841cd546e806557e82be3a5aadf6d1fa7f14bd817261fe81dd1c',
    target:'assembly-plan'
  });
  function joyUpObservance(){
    return {id:JOY_UP.target,heading:'The Tuesday Joy Up',cadence:'Tuesdays',
      passages:[{id:'opening',text:'On Tuesdays, members often share a Joy Up with the company: something that warmed the heart or simply made them happy.',
        sources:[{kind:'annal',entryId:JOY_UP.entryId,digest:JOY_UP.digest,label:'Supporting Annals entry',portrait:null}]}]};
  }
  function openingObservances(current, hash) {
    if (current?.schemaVersion !== 2 || current.revision !== 3 || hash(current) !== OBSERVANCES_BASE)
      throw new Error('The approved opening requires exact signed History revision 3');
    var christisch=christischTreatments();
    return {
      observances:[
        {id:'monthly-observance',heading:'The Monthly Stammtisch',cadence:'Third Friday',passages:[
          {id:'opening',text:'The company assembles on the third Friday of each month at eight o’clock, Toronto time. The calendar, at least, has been relieved of further deliberation.',sources:[{kind:'record',ref:'monthly-stammtisch'}]}
        ]},
        {id:'assembly-observance',heading:'Annual Gentlemen’s Assembly',cadence:'Annual',passages:[
          {id:'opening',text:'Once a year the company assembles away from its usual quarters, generally at a cottage. A change of premises does not require a reduction in ceremony.',sources:[{kind:'record',ref:'huntsville-assembly'}]}
        ]},
        {id:'celebration-of-life-observance',heading:'Celebration of Life',cadence:'Throughout the year',passages:[
          {id:'opening',text:'The Club maintains a competition of celebrity selections and a record of remembrance for those who have died. The competition has its own rules and register.',sources:[{kind:'record',ref:'remembrance-speech'}]}
        ]},
        christisch.observance
      ],
      chapters:current.chapters.map(function(chapter){
        if (chapter.id !== 'traditions') return chapter;
        return Object.assign({},chapter,{passages:chapter.passages.concat([christisch.passage])});
      })
    };
  }
  return Object.freeze({empty:empty,claim:claim,propose:propose,apply:apply,withdraw:withdraw,resolve:resolve,chapters:chapters,
    openingObservances:openingObservances,christischTreatments:christischTreatments,
    christischArchive:CHRISTISCH_ARCHIVE,joyUp:JOY_UP,joyUpObservance:joyUpObservance,assemblyProposal:ASSEMBLY_PROPOSAL});
})();
if(typeof module!=='undefined'&&module.exports)module.exports=AnnalsHistory;
