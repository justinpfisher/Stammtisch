import { createHash,createHmac,timingSafeEqual } from 'node:crypto';
import { readFile,writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import display from './PublicDisplay.js';
import History from './HistoryCore.js';
import { validateBoundHistory, subtractStaleHistory } from './BoundHistory.mjs';

export const HISTORY_MODE='source-grounded-history-revision-v1';
export const HISTORY_DESTINATIONS_MODE='source-grounded-history-destinations-v1';
const SHARED_NAVIGATION = Object.freeze({
  'index.html':'home',
  'location.html':'assembly',
  'celebration.html':'col',
  'photos.html':'annals-sub',
  'col-revisions.html':'col-sub',
  'col-rules-version.html':'col-sub'
});
const canonical=value=>Array.isArray(value)?value.map(canonical):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])])):value;
export const historyDigest=value=>createHash('sha256').update(JSON.stringify(canonical(value))).digest('hex');
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).sort().join(',')===[...keys].sort().join(',');
export const emptyHistory=()=>({schemaVersion:1,revision:0,chapters:[],updatedAt:''});
export function validateHistory(value){
  if(value?.schemaVersion===2||value?.schemaVersion===3) return validateBoundHistory(value);
  if(!exact(value,['schemaVersion','revision','chapters','updatedAt'])||value.schemaVersion!==1||!Number.isSafeInteger(value.revision)||value.revision<0||!Array.isArray(value.chapters)||value.chapters.length>4||typeof value.updatedAt!=='string'||value.revision>0&&!Number.isFinite(Date.parse(value.updatedAt)))throw Error('Invalid public history');
  const ids=new Set();
  for(const c of value.chapters){
    if(!exact(c,['id','heading','paragraphs'])||!['origins','gatherings','assemblies','traditions'].includes(c.id)||ids.has(c.id)||typeof c.heading!=='string'||c.heading.length>80||!c.heading.trim()||!Array.isArray(c.paragraphs)||!c.paragraphs.length||c.paragraphs.length>150)throw Error('Invalid history chapter');
    ids.add(c.id);
    for(const text of [c.heading,...c.paragraphs])if(typeof text!=='string'||!text.trim()||text.length>1500||/\b(?:motherfucker|motherfucking|fucking|fucked|fucker|fuck|bullshit|shitty|shit|asshole|bastard|bitch|cunt|dickhead)\b/i.test(text)||/[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?:\/\/|<[^>]+>/i.test(text))throw Error('Unsafe history text');
  }
  return value;
}
export function applyHistoryRevision({current,event,secret,enabled,now=new Date()}){
  validateHistory(current);
  if(enabled!==true||typeof secret!=='string'||secret.length<32||event?.action!=='annals-history-revision'||!exact(event.client_payload,['document','approval']))throw Error('History authority unavailable');
  const {document,approval}=event.client_payload;
  validateHistory(document);
  if(document.schemaVersion<current.schemaVersion)throw Error('History downgrade would discard source bindings');
  const mode=document.schemaVersion===3?HISTORY_DESTINATIONS_MODE:HISTORY_MODE;
  const fields=['mode','previousDigest','contentSha256','issuedAt','signature'];
  if(document.schemaVersion===3&&approval&&Object.hasOwn(approval,'attestations'))fields.push('attestations');
  if(!exact(approval,fields)||approval.mode!==mode||approval.previousDigest!==historyDigest(current)||approval.contentSha256!==historyDigest(document)||document.revision!==current.revision+1||approval.issuedAt!==document.updatedAt||!Number.isFinite(Date.parse(approval.issuedAt))||now.getTime()-Date.parse(approval.issuedAt)>86400000||Date.parse(approval.issuedAt)>now.getTime()+60000||!/^[a-f0-9]{64}$/.test(approval.signature))throw Error('Stale or altered history revision');
  const {signature,...proof}=approval;
  const expected=createHmac('sha256',secret).update(JSON.stringify(canonical({document,approval:proof}))).digest();
  if(!timingSafeEqual(expected,Buffer.from(signature,'hex')))throw Error('Invalid history signature');
  if(document.schemaVersion===3){
    verifyDestinationTransition(current,document);
    verifyAttestedChanges(current,document,approval.attestations);
  }
  return document;
}

function attestedScopes(document){
  const found=new Map();
  for(const [destination,sections] of [['history',document.chapters],['observance',document.observances||[]]]){
    if(document.schemaVersion!==3)continue;
    for(const section of sections)for(const passage of section.passages){
      const attested=passage.sources.filter(source=>source.kind==='attested');
      if(attested.length&&attested.length!==passage.sources.length)throw Error('Ambiguous destination attestation');
      for(const {fingerprint} of attested){
        if(found.has(fingerprint))throw Error('Duplicate destination attestation');
        const scope={destination,target:section.id,passage:passage.id,fingerprint};
        found.set(fingerprint,{scope,text:passage.text,heading:section.heading,cadence:section.cadence??null});
      }
    }
  }
  return found;
}

function verifyAttestedChanges(current,document,attestations){
  const before=attestedScopes(current),after=attestedScopes(document), expected=[];
  for(const [fingerprint,record] of before){
    if(!after.has(fingerprint))expected.push({action:'withdraw',...record.scope});
    else if(historyDigest(after.get(fingerprint))!==historyDigest(record))throw Error('Attested passage or destination was changed');
  }
  for(const [fingerprint,{scope}] of after)if(!before.has(fingerprint))expected.push({action:'integrate',...scope});
  if(!expected.length&&attestations===undefined)return;
  const stable=operations=>operations.slice().sort((a,b)=>a.fingerprint.localeCompare(b.fingerprint));
  const replacedAssemblyScopes=expected.filter(a=>a.action==='withdraw'&&display.assemblyTarget(a.target)&&
    expected.some(b=>b.action==='integrate'&&a.target===b.target)).length;
  const limit=expected.every(a=>a.action==='withdraw')?30:2+replacedAssemblyScopes;
  if(!Array.isArray(attestations)||!expected.length||expected.length>limit||
    attestations.length!==expected.length||
    attestations.some(a=>!exact(a,['action','destination','target','passage','fingerprint'])||typeof a.fingerprint!=='string')||
    historyDigest(stable(attestations))!==historyDigest(stable(expected)))
    throw Error('Mismatched source attestation scope');
  const affected=new Set(expected.map(a=>a.fingerprint));
  const strip=sections=>sections.flatMap(section=>{
    const passages=section.passages.flatMap(p=>{
      const sources=p.sources.filter(s=>s.kind!=='attested'||!affected.has(s.fingerprint));
      return sources.length?[{...p,sources}]:[];
    });
    return passages.length?[{...section,passages}]:[];
  });
  const rest=value=>({chapters:strip(value.chapters),observances:strip(value.observances||[]),
    christischAnnalsRetired:value.christischAnnalsRetired,annalsRelocations:value.annalsRelocations});
  if(current.schemaVersion!==3||historyDigest(rest(current))!==historyDigest(rest(document)))
    throw Error('Source-attested revision would change unrelated content');
}

function verifyDestinationTransition(current,document){
  const {chapters,observances,christischAnnalsRetired}=document;
  if(current.schemaVersion!==3){
    const approved=History.openingObservances(current,historyDigest);
    if(christischAnnalsRetired||document.annalsRelocations||historyDigest({chapters,observances})!==historyDigest(approved))
      throw Error('The combined opening differs from its approved treatments');
    return;
  }
  const before=current.annalsRelocations||[], after=document.annalsRelocations||[];
  if(historyDigest(before)!==historyDigest(after)){
    const next=after[before.length];
    const target=next&&current.observances.find(o=>o.id===next.target);
    const isAssembly=next&&historyDigest(next)===historyDigest(History.assemblyProposal);
    if(after.length!==before.length+1||historyDigest(after.slice(0,-1))!==historyDigest(before)||
      !isAssembly&&!target?.passages.some(p=>p.sources.some(s=>s.kind==='annal'&&s.entryId===next.entryId&&s.digest===next.digest))||
      christischAnnalsRetired!==current.christischAnnalsRetired||
      historyDigest({chapters,observances})!==historyDigest({chapters:current.chapters,observances:current.observances}))
      throw Error('Annals relocation requires its previously published Observance and exact source');
  }
  if(current.christischAnnalsRetired===christischAnnalsRetired)return;
  const approved=History.christischTreatments();
  const observance=current.observances.find(o=>o.id==='christisch');
  const passage=current.chapters.find(c=>c.id==='traditions')?.passages.find(p=>p.id==='christisch-v1');
  if(!christischAnnalsRetired||!observance||!passage||
    historyDigest({observance,passage})!==historyDigest(approved)||
    historyDigest({chapters,observances})!==historyDigest({chapters:current.chapters,observances:current.observances}))
    throw Error('Christisch card retirement requires both exact earlier published treatments');
}
export function renderHistory(document){
  validateHistory(document);
  return display.historyPage(document);
}

// Only the first signed combined edition changes the label on static pages.
// Refuse chrome drift rather than replacing copies of text in page content.
export function renderObservancesNavigation(file,html){
  const section=SHARED_NAVIGATION[file];
  if(!Object.hasOwn(SHARED_NAVIGATION,file))throw Error('Unknown navigation page');
  for(const render of [display.siteHeader,display.siteFooter]){
    const before=render(section,false),after=render(section,true);
    if(html.split(before).length!==2)throw Error('Unexpected shared navigation markup');
    html=html.replace(before,after);
  }
  return html;
}

async function main(){
  if(process.env.ANNALS_HISTORY_RELEASE_ENABLED!=='true'||!process.env.ANNALS_HISTORY_SIGNING_KEY||process.env.ANNALS_HISTORY_SIGNING_KEY===process.env.ANNALS_PUBLISH_SIGNING_KEY)throw Error('History release not qualified');
  const current=JSON.parse(await readFile('data/club-history.json','utf8'));
  const event=JSON.parse(await readFile(process.env.GITHUB_EVENT_PATH,'utf8'));
  const document=applyHistoryRevision({current,event,secret:process.env.ANNALS_HISTORY_SIGNING_KEY,enabled:true});
  const {buildPublishedAnnals}=await import('./ApprovedRenderer.mjs');
  const archive=JSON.parse(await readFile('data/annals-approved.json','utf8'));
  const editorial=JSON.parse(await readFile('data/annals-editorial-photos.json','utf8'));
  const rendered=buildPublishedAnnals(archive.entries,archive.approvals,process.env.ANNALS_PUBLISH_SIGNING_KEY,document,editorial);
  if(subtractStaleHistory(document,archive.entries,archive.approvals,new Date())!==document)
    throw Error('History source or portrait does not match the current signed Annals');
  const navigation=current.schemaVersion<3&&document.schemaVersion===3?
    await Promise.all(Object.keys(SHARED_NAVIGATION).map(async file=>
      [file,renderObservancesNavigation(file,await readFile(file,'utf8'))])):[];
  const assembly=navigation.find(([file])=>file==='location.html')?.[1]??await readFile('location.html','utf8');
  const hasAssembly=assembly.includes('<!-- Signed Assembly programme -->');
  const assemblyRelocated=doc=>(doc.annalsRelocations||[]).some(r=>r.entryId===History.assemblyProposal.entryId);
  if(!assemblyRelocated(current)&&assemblyRelocated(document)&&
    (!hasAssembly||!display.verifiedAssemblyProgramme(current,assembly)||
      !archive.approvals.some(r=>r.entryId===History.assemblyProposal.entryId&&r.contentSha256===History.assemblyProposal.digest)))
    throw Error('The confirmed Assembly plan and exact approved proposal must precede retirement');
  if(!hasAssembly&&(document.observances||[]).some(o=>display.assemblyTarget(o.id)))
    throw Error('Missing published Assembly page template');
  const nextAssembly=hasAssembly?display.renderAssembly(document,assembly):assembly;
  await writeFile('data/club-history.json',JSON.stringify(document,null,2)+'\n');
  await writeFile('history.html',renderHistory(document)+'\n');
  await writeFile('annals.html',rendered.html+'\n');
  for(const [file,html] of navigation)await writeFile(file,html);
  if(nextAssembly!==assembly)await writeFile('location.html',nextAssembly);
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))main().catch(()=>{console.error('History revision rejected; no private details logged.');process.exitCode=1;});
