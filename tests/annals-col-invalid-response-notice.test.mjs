/* Fictional CoL failure handling: no live mail, provider, Drive or signed release. */
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const production = readFileSync(new URL('../scripts/annals/RulesProduction.gs',import.meta.url),'utf8');
const responseCore = readFileSync(new URL('../scripts/annals/ProductionCore.js',import.meta.url),'utf8');
const core = readFileSync(new URL('../scripts/annals/RulesCore.js',import.meta.url),'utf8');
const messageId = 'a'.repeat(64);
const address = 'fictional.member@example.test';
const originalText = 'Updated fictional CoL rules: the actual original wording remains private.';
const source = {sourceId:messageId,senderAuthenticated:true,rulesAuthorityVersion:2,
  rulesActivationEligible:true,aiConsentActive:true,source:{
    sender:address,subject:'Fictional CoL update',excerpt:originalText,
    receivedAt:'2026-10-18T17:00:00Z',sourceTruncated:false,
    subjectTruncated:false,excerptTruncated:false}};
const base = {id:'col-fixture-base',digest:'f'.repeat(64),verified:true,
  effectiveAt:'2026-10-01T00:00:00Z',provisions:{
  POINTS:'## POINTS\n\nOriginal fictional calculation.'}};
const assessment = {intent:'operative',requestExcerpt:'AI paraphrase absent from source',
  changes:[{provision:'POINTS',before:base.provisions.POINTS,
    after:'## POINTS\n\nAI-generated fictional calculation.',
    sourceExcerpt:'AI-generated text absent from member message'}],
  explanation:'A fictional request.',clarification:'',effectiveAt:'',
  retrospective:{requested:false,period:'',results:'',clubAgreementExcerpt:''},correctionOf:''};
const response = {status:'completed',output:[{type:'message',content:[
  {type:'output_text',text:JSON.stringify(assessment)}]}]};

function fixture(ownerNoticeFails=false){
  const props={ANNALS_RULES_ACCEPT_FROM:'2026-10-01T00:00:00Z',
    ANNALS_AI_ENABLED:'true',ANNALS_OWNER_EMAIL:'owner@example.test',
    ANNALS_REVIEW_URL:'https://example.test/private',
    ANNALS_BUDGET_LEDGER:JSON.stringify({reservedCents:0})};
  const written=new Map(),notices=[],outcomes=[],calls=[];
  const ctx=vm.createContext({Utilities:{formatDate:()=> '2026-10'}});
  vm.runInContext(responseCore,ctx);
  vm.runInContext(core,ctx);
  vm.runInContext(production,ctx);
  Object.assign(ctx,{
    annalsProps_:()=>({getProperty:k=>props[k]??null,setProperty:(k,v)=>{props[k]=v;}}),
    annalsFolder_:()=>({}),annalsRoot_:()=>({}),
    annalsRead_:(_,name)=>name==='source-private.json'?source:written.get(name)||null,
    annalsRulesReady_:()=>true,annalsConsentActive_:()=>true,
    annalsStandingPublicationActive_:()=>true,
    annalsPublisherDispatchReady_:()=>true,
    annalsStagedRulesReady_:()=>false,
    annalsFile_:(_,name)=>written.get(name)||null,
    annalsWriteOnce_:(_,name,value)=>{
      if(written.has(name))throw Error('A one-shot record would be overwritten');
      written.set(name,value);
    },
    annalsRecordAttemptOutcome_:(_,reason,httpStatus)=>outcomes.push({reason,httpStatus}),
    annalsRuleNotice_:(_,to,kind,body)=>{
      if(ownerNoticeFails&&kind==='invalid-response-owner'&&!written.has('fictional-notice-io-failed')){
        written.set('fictional-notice-io-failed',true);throw Error('fictional failure before reservation');
      }
      const name='rules-'+kind+'-notice-private.json';
      if(written.has(name))return false;
      written.set(name,{state:'sent'});notices.push({to,kind,body});return true;
    },
    annalsAiSourceText_:s=>s.source.subject+'\n'+s.source.excerpt,
    annalsSpeakerIdentities_:()=>({[address]:'fish'}),
    AnnalsProduction:{...ctx.AnnalsProduction,reserve:x=>x},
    UrlFetchApp:{fetch:url=>{
      calls.push(url);
      if(url.includes('col-rules-versions.json'))return{
        getResponseCode:()=>200,getContentText:()=>JSON.stringify({versions:[base]})};
      if(url.includes('/v1/responses'))return{
        getResponseCode:()=>200,getContentText:()=>JSON.stringify({...response,model:ctx.AnnalsProduction.MODEL,
          output:[{...response.output[0],role:'assistant',status:'completed'}]})};
      throw Error('Unexpected external request');
    }}
  });
  return {ctx,written,notices,outcomes,calls};
}

test('unmapped AI prose is held without publication or a second provider attempt and alerts owner',()=>{
  const f=fixture();
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.deepEqual(f.outcomes,[{reason:'invalid_response',httpStatus:200}]);
  assert.equal(f.written.has('ai-attempt-private.json'),true);
  assert.equal(f.written.has('ai-response-private.json'),true);
  assert.equal(f.written.has('col-rule-request-private.json'),false);
  assert.deepEqual(f.notices.map(v=>v.kind),
    ['received','invalid-response-owner']);
  assert.equal(f.notices.at(-1).to,'owner@example.test');
  assert.doesNotMatch(f.notices.at(-1).body,/AI paraphrase absent|AI-generated fictional|fictional calculation/);
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,1);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,1);
  assert.equal(f.notices.length,2);
});

test('failed owner notification does not undo the one-shot CoL response hold',()=>{
  const f=fixture(true);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.has('ai-attempt-private.json'),true);
  assert.equal(f.written.has('ai-response-private.json'),true);
  assert.equal(f.written.has('col-rule-request-private.json'),false);
  assert.deepEqual(f.outcomes,[{reason:'invalid_response',httpStatus:200}]);
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,1);
});

test('a later natural scan recovers an unreserved owner notice once without replaying interpretation',()=>{
  const f=fixture(true);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.has('rules-invalid-response-owner-notice-private.json'),false);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.get('rules-invalid-response-owner-notice-private.json').state,'sent');
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,1);
  assert.deepEqual(f.notices.map(n=>n.kind),['received','invalid-response-owner']);
});

test('failed model mapping of a complete rule rewrite retains a verbatim source outline, not a release',()=>{
  const f=fixture();
  const originalRead=f.ctx.annalsRead_;
  const complete={...source,source:{...source.source,
    excerpt:['Here are the complete updated rules.',
      'CELEBRATION OF LIFE POOL','POINTS','An invented rule.',
      'DIAMONDS','An invented protection.',
      'WINNING','An invented annual term.'].join('\n')}};
  f.ctx.annalsRead_=(folder,name)=>name==='source-private.json'?complete:originalRead(folder,name);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,1);
  assert.equal(f.written.get('col-source-outline-private.json').state,'awaiting_implementation');
  assert.equal(f.written.has('col-rule-request-private.json'),false);
  assert.deepEqual(f.notices.map(n=>n.kind),['received','source-outline-owner']);
  assert.deepEqual(f.outcomes,[{reason:'invalid_response',httpStatus:200}]);
});


const addendum = {...source,source:{...source.source,
  excerpt:'Here are two new additions to incorporate into the Celebration of Life\nrules. Thanks!\n\n--\n\nFIRST NEW RULE\n\nOne original\nsentence.\n\nSECOND NEW RULE\n\nAnother original provision.'}};

test('explicit authored addenda enter implementation once without an AI call or duplicate acknowledgement',()=>{
  const f=fixture(),read=f.ctx.annalsRead_;
  f.ctx.annalsRead_=(folder,name)=>name==='source-private.json'?addendum:read(folder,name);
  f.written.set('rules-ack-notice-private.json',{state:'sent'});
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  const outline=f.written.get('col-source-outline-private.json');
  assert.deepEqual(Array.from(outline.sections,s=>s.text),
    ['FIRST NEW RULE\n\nOne original\nsentence.','SECOND NEW RULE\n\nAnother original provision.']);
  assert.equal(f.written.get('col-rule-outcome-private.json').code,'RULE_ADDENDUM');
  assert.equal(f.calls.filter(url=>url.includes('/v1/responses')).length,0);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.deepEqual(f.notices.map(n=>n.kind),['source-outline-owner']);
});

test('older spent response with two false targets uses exact addenda, preserves the old exception and spends nothing',()=>{
  const f=fixture(),read=f.ctx.annalsRead_;
  f.ctx.annalsRead_=(folder,name)=>name==='source-private.json'?addendum:read(folder,name);
  f.written.set('ai-attempt-private.json',{purpose:'col_rule_request_v2',model:'gpt-4.1-mini-2025-04-14'});
  f.written.set('col-base-version-private.json',base);
  f.written.set('ai-outcome-private.json',{reason:'invalid_response'});
  f.written.set('rules-invalid-response-owner-notice-private.json',{state:'sent'});
  const invalid={...assessment,requestExcerpt:'Fictional CoL update',
    changes:[{...assessment.changes[0],sourceExcerpt:'One original sentence.'},
      {...assessment.changes[0],sourceExcerpt:'Another original provision.'}]};
  delete invalid.changes[0].before;
  delete invalid.changes[1].before;
  f.written.set('ai-response-private.json',{purpose:'col_rule_request_v2',httpStatus:200,responseText:JSON.stringify({
    ...response,output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(invalid)}]}]})});
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.get('col-rule-outcome-private.json').code,'RULE_DUPLICATE_TARGET');
  assert.equal(f.written.get('col-source-outline-private.json').state,'awaiting_implementation');
  assert.equal(f.written.get('ai-outcome-private.json').reason,'invalid_response');
  assert.equal(f.written.has('col-rule-request-private.json'),false);
  assert.deepEqual(f.calls,[]);
  assert.deepEqual(f.notices,[]);
});

test('a saved ordinary response recovers exact wrapped source and canonical before without another request',()=>{
  const f=fixture(),read=f.ctx.annalsRead_;
  const wrapped={...source,source:{...source.source,excerpt:'Please update the fictional total to\nexactly four points.'}};
  f.ctx.annalsRead_=(folder,name)=>name==='source-private.json'?wrapped:read(folder,name);
  f.written.set('ai-attempt-private.json',{purpose:'col_rule_request_v2',model:'gpt-4.1-mini-2025-04-14'});
  f.written.set('col-base-version-private.json',base);
  const fixed={...assessment,requestExcerpt:'Please update the fictional total to exactly four points.',
    changes:[{provision:'POINTS',after:'The fictional total is four points.',
      sourceExcerpt:'the fictional total to exactly four points.'}]};
  f.written.set('ai-response-private.json',{purpose:'col_rule_request_v2',httpStatus:200,responseText:JSON.stringify({
    ...response,output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(fixed)}]}]})});
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),true);
  const r=f.written.get('col-rule-request-private.json');
  assert.equal(r.changes[0].before,base.provisions.POINTS);
  assert.equal(r.changes[0].after,'## POINTS\n\nThe fictional total is four points.');
  assert.equal(r.changes[0].sourceExcerpt,'the fictional total to\nexactly four points.');
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.deepEqual(f.calls,[]);
  assert.deepEqual(f.notices.map(n=>n.kind),['engineering-needed']);
});

test('a stored CoL response cannot change its reserved model or trigger another interpretation',()=>{
  const f=fixture();
  const model='gpt-4.1-mini-2025-04-14';
  f.written.set('ai-attempt-private.json',{purpose:'col_rule_request_v2',model});
  f.written.set('col-base-version-private.json',base);
  f.written.set('ai-response-private.json',{purpose:'col_rule_request_v2',httpStatus:200,
    model:f.ctx.AnnalsProduction.MODEL,responseText:JSON.stringify(response)});
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.get('col-rule-outcome-private.json').code,'RULE_PROVIDER_PAYLOAD');
  assert.equal(f.written.has('col-rule-request-private.json'),false);
  assert.deepEqual(f.calls,[]);
});

test('the request contract supplies exact catalog keys and reserves comparison to the server',()=>{
  const f=fixture(),request=f.ctx.annalsRuleRequest_(source,base),schema=request.text.format.schema;
  assert.equal(request.model,'gpt-6-luna');
  assert.equal(request.reasoning.effort,'none');
  const child=schema.properties.changes.items;
  assert.deepEqual(Array.from(child.required),['provision','after','sourceExcerpt']);
  assert.deepEqual(Array.from(child.properties.provision.enum),['POINTS']);
  assert.equal(schema.properties.explanation.maxLength,1000);
  assert.equal(child.properties.sourceExcerpt.maxLength,2000);
  assert.equal(f.ctx.AnnalsRules.additionsOutline(
    {...f.ctx.annalsRuleSourceFacts_(addendum),senderAuthenticated:false},base,'col-fictional'),null);
});


test('a saved valid request whose owner handoff was interrupted resumes without an AI or dispatch attempt',()=>{
  const f=fixture();
  f.written.set('col-rule-request-private.json',{state:'awaiting_implementation'});
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.deepEqual(f.calls,[]);
  assert.deepEqual(f.notices.map(n=>n.kind),['engineering-needed']);
});


test('large bounded CoL responses reuse the parser without expanding the normal Annals ceiling',()=>{
  const f=fixture(),large={data:'v'.repeat(32000)};
  const raw={status:'completed',output:[{type:'message',content:[{type:'output_text',text:JSON.stringify(large)}]}]};
  assert.throws(()=>f.ctx.AnnalsProduction.responseOutput(raw),/Invalid AI output/);
  assert.equal(f.ctx.AnnalsProduction.responseOutput(raw,100000).data.length,32000);
  raw.output[0].content[0].text=JSON.stringify({data:'v'.repeat(100001)});
  assert.throws(()=>f.ctx.AnnalsProduction.responseOutput(raw,100000),/Invalid AI output/);
});


test('a contrary subject keeps a verbatim addendum out of the operative implementation route',()=>{
  const f=fixture(),rules=f.ctx.AnnalsRules;
  const facts=f.ctx.annalsRuleSourceFacts_(addendum);
  assert.equal(rules.additionsOutline({...facts,subject:'For discussion only — not adopted'},
    base,'col-fictional'),null);
  assert.equal(rules.additionsOutline({...facts,subject:'Annual draft — added rules'},
    base,'col-fictional').kind,'member-rule-additions-outline-v1');
});

test('an interrupted response leaves a complete replacement with the owner without another provider attempt',()=>{
  const f=fixture(),read=f.ctx.annalsRead_;
  const complete={...source,source:{...source.source,
    excerpt:['Here are the complete updated rules.',
      'CELEBRATION OF LIFE POOL','POINTS','An invented rule.',
      'DIAMONDS','An invented protection.',
      'WINNING','An invented annual term.'].join('\n')}};
  f.ctx.annalsRead_=(folder,name)=>name==='source-private.json'?complete:read(folder,name);
  f.written.set('ai-attempt-private.json',{purpose:'col_rule_request_v2',model:'gpt-4.1-mini-2025-04-14'});
  f.written.set('col-base-version-private.json',base);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.ctx.annalsProcessRuleRequest_(messageId),false);
  assert.equal(f.written.get('col-source-outline-private.json').kind,'complete-member-rewrite-outline-v1');
  assert.equal(f.written.get('col-rule-outcome-private.json').state,'awaiting_implementation');
  assert.equal(f.written.get('col-rule-outcome-private.json').code,'RULE_RESPONSE_MISSING');
  assert.deepEqual(f.notices.map(notice=>notice.kind),['source-outline-owner']);
  assert.deepEqual(f.calls,[]);
  assert.equal(f.written.has('col-rule-request-private.json'),false);
});
