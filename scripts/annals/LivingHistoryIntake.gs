/* Private, deterministic living History evidence gate; no mailbox or model calls here. */
var AnnalsLivingHistory=(function(){
  'use strict';
  var titles={fish:'Justin',marc:'Marc',matt:'Matt',ken:'Ken',jamie:'Jamie',jerome:'Jerome'};
  var example=/\b(?:hypothetical|fiction(?:al)?|suppose|imagine|for example|if only|pretend|made-up|test fixture|staged example|(?:sample|example) submission|simulated)\b/i;
  function containsSpan(text, span){
    if(typeof text!=='string'||!span)return false;
    for(var at=text.indexOf(span);at>=0;at=text.indexOf(span,at+1)){
      var before=text.slice(0,at), after=text.slice(at+span.length);
      if((!before.trim()||/[.!?]\s+$|\r?\n[ \t]*$/.test(before))&&
        (!after.trim()||/^[ \t]*[\r\n]/.test(after)||/[.!?]$/.test(span)&&/^\s/.test(after)))return true;
    }
    return false;
  }
  function fromEntry(p,entryId){
    return /^(?:claim-[a-f0-9]{24}|narrative-[a-f0-9]{24}-[1-9][0-9]*)$/.test(p.id)&&p.sources.length===1&&
      p.sources[0].kind==='annal'&&p.sources[0].entryId===entryId;
  }
  function creditLead(name,frame,reworded){
    if(reworded)return 'As '+(name||'one member')+' remembers it, ';
    if(frame==='club_record')return 'For the Club’s record, '+(name||'one member')+' recalls: ';
    if(frame==='tradition')return 'The tradition, as '+(name||'one member')+' remembers it: ';
    return (name||'A member')+' recalls: ';
  }
  function removeRevokedCredit(current,chapters,entryId,portrait){
    for(var chapter of chapters){
      var changed=false;
      var passages=chapter.passages.map(function(p){
        if(!fromEntry(p,entryId)||!p.sources[0].portrait||p.sources[0].portrait===portrait)return p;
        var source=p.sources[0],text=p.text;
        if(Object.prototype.hasOwnProperty.call(titles,source.portrait)){
          for(var frame of [['recollection',false],['club_record',false],['tradition',false],['club_record',true]]){
            var lead=creditLead(titles[source.portrait],frame[0],frame[1]);
            if(!text.startsWith(lead))continue;
            text=creditLead(null,frame[0],frame[1])+text.slice(lead.length);
            break;
          }
        }
        changed=true;
        return Object.assign({},p,{text:text,sources:[Object.assign({},source,{portrait:null})]});
      });
      if(changed)return Object.assign({},current,{chapters:current.chapters.map(function(c){
        return c===chapter?Object.assign({},c,{passages:passages}):c;
      })});
    }
    return current;
  }

  function authoredBody(body){
    return body.split(/^[ \t]*(?:>|(?:from|sent|subject|to|cc|bcc)[ \t]*:|(?:-+[ \t]*)?(?:forwarded|original) message\b)/im,1)[0];
  }
  function originalClaims(claims,source){
    var original=source.source;
    if(typeof original.subject!=='string'||typeof original.excerpt!=='string'||
      /^\s*fwd?:/i.test(original.subject)||example.test(original.subject+'\n'+original.excerpt))return false;
    var own={subject:original.subject,excerpt:authoredBody(original.excerpt)};
    var screened=AnnalsAuto.safeSource(original.subject,original.excerpt,false);
    return screened.valid&&claims.every(function(c){
      return typeof c.span==='string'&&c.span.length>=18&&c.span.trim()===c.span&&
        !/["“”«»<>\r\n]/.test(c.span)&&!AnnalsAuto.sensitiveText(c.span)&&AnnalsAuto.censor(c.span)===c.span&&
        containsSpan(own[c.field],c.span)&&containsSpan(screened[c.field],c.span);
    });
  }
  var mealTargets={
    'friday-dinner':'Friday dinner','saturday-breakfast':'Saturday breakfast',
    'saturday-dinner':'Saturday dinner','sunday-breakfast':'Sunday breakfast'
  };
  var approvedNames='Justin|Marc|Matt|Ken|Jamie|Jerome';

  function assemblyChange(op,source,edition,separate){
    if(!originalClaims([op],source))return null;
    var authored=authoredBody(source.source.excerpt);
    var body=separate?authored.replace(separate.excerpt,''):authored;
    var paragraphs=(op.field==='subject'?source.source.subject:body).split(/\r?\n[ \t]*\r?\n/);
    var block=paragraphs.filter(function(paragraph){return paragraph.includes(op.span);});
    if(block.length!==1)return null;
    var context=source.source.subject+'\n'+block[0];
    if(/\b(?:unconfirmed|not (?:confirmed|decided|final|settled|going ahead)|no longer|did not go ahead|scratch that|propos(?:als?|e|ed) only)\b/i.test(authored))return null;
    if(/\b(?:should|could|might|maybe|propos(?:als?|e|ed)|suggest(?:ions?|ed)?|only (?:an? )?ideas?|not (?:confirmed|decided|final|settled|going ahead)|would|undecided|if|whether|tentative|last (?:year|winter|February)|no longer|did not go ahead)\b|\?/i.test(context))return null;
    var years=context.match(/\b(?:19|20)\d\d\b/g)||[];
    if(years.some(function(year){return year!==edition;}))return null;
    var text=op.span.replace(/^Correction:\s*/i,'');
    if(Object.prototype.hasOwnProperty.call(mealTargets,op.target)){
      var meal=mealTargets[op.target], direct=new RegExp('^(?:For (?:the Assembly, )?)?'+meal+'(?: will be made by| will be cooked by| is| goes to|:| [–—-])\\s*('+approvedNames+')[.!]?$','i');
      var reverse=new RegExp('^('+approvedNames+')(?: will cook| will make| is cooking| is making| is in charge of| has) '+meal+'(?: at the Assembly)?[.!]?$','i');
      var roles=direct.exec(text)||reverse.exec(text);
      return roles?Object.values(titles).find(function(name){return name.toLowerCase()===roles[1].toLowerCase();}):null;
    }
    if(op.target==='sous-chefs'){
      var pair=new RegExp('^('+approvedNames+') and ('+approvedNames+') (?:are|will be) (?:the )?sous-chefs(?: for (?:the )?dinners)?[.!]?$','i').exec(text);
      if(!pair||pair[1].toLowerCase()===pair[2].toLowerCase())return null;
      return pair.slice(1,3).map(function(part){return Object.values(titles).find(function(name){return name.toLowerCase()===part.toLowerCase();});}).join(' and ');
    }
    var topic={
      snacks:/\b(?:snacks?|refreshments)\b/i,leftovers:/\bleftovers?\b/i,
      programme:/\b(?:programme|schedule|activity|activities|programme item)\b/i,
      presentations:/\b(?:presentation|presentations|PowerPoint)\b/i,
      traditions:/\b(?:tradition|custom|each year|every year)\b/i
    }[op.target];
    if(!topic||!topic.test(text)||!/[.!]$/.test(text)||
      /^\s*(?:I|we|you|please|let(?:'s| us)|remember)\b/i.test(text)||
      (['presentations','traditions'].includes(op.target)&&
        !/\b(?:optional|usually|often|generally|each year|every year|tradition|custom)\b/i.test(text)))return null;
    return text;
  }

  function supportedClaims(claims,source,entry){
    return originalClaims(claims,source)&&claims.every(function(c){
      return [entry.title,entry.summary].some(function(t){return containsSpan(t,c.span);});
    });
  }
  return Object.freeze({fromEntry:fromEntry,removeRevokedCredit:removeRevokedCredit,
    authoredBody:authoredBody,originalClaims:originalClaims,supportedClaims:supportedClaims,assemblyChange:assemblyChange});
})();

function annalsHistoryPublicEdition_(state,requireRenderedPage){
  var serial=AnnalsProduction.serial;
  var live=JSON.parse(annalsHistoryReadPublic_('https://stammtischbrewery.com/data/club-history.json'));
  if(annalsHash_(serial(live))!==state.digest)return null;
  var main=JSON.parse(annalsHistoryReadPublic_('https://raw.githubusercontent.com/justinpfisher/Stammtisch/main/data/club-history.json'));
  if(annalsHash_(serial(main))!==state.digest)return null;
  if(requireRenderedPage&&annalsHistoryReadPublic_('https://stammtischbrewery.com/history.html')!==AnnalsPublicDisplay.historyPage(live)+'\n')return null;
  return live;
}

function annalsHistoryIntakeContext_(){
  if(typeof AnnalsHistoryNarrative==='undefined'||
      annalsProps_().getProperty('ANNALS_HISTORY_PUBLICATION_ENABLED')!=='true')return null;
  var state;
  try{state=annalsBoundMaintenanceState_(false,true);}
  catch(error){
    var known=annalsRead_(annalsRoot_(),'history-published-private.json');
    if(known&&known.schemaVersion===3&&known.christischAnnalsRetired)return {destinationsUnavailable:true};
    throw error;
  }
  var edition=state.current, routed=edition.schemaVersion===3&&edition.christischAnnalsRetired;
  var proof=annalsRead_(state.root,'history-context-live-private.json');
  if(!proof||proof.revision!==edition.revision||proof.digest!==state.digest||!Number.isFinite(Date.parse(proof.verifiedAt))){
    // The exact-edition receipt already written by an earlier deployment is sufficient.
    var pending=annalsRead_(state.root,'history-pending-private.json');
    if(!pending||pending.verificationKind!=='exact_site'||pending.verifiedRevision!==edition.revision||
       pending.document?.revision!==edition.revision||pending.approval?.contentSha256!==state.digest)
      return routed?{destinationsUnavailable:true}:null;
    var published=annalsRead_(state.root,'history-live-'+edition.revision+'-private.json');
    if(!published||published.digest!==state.digest||!Number.isFinite(Date.parse(published.verifiedAt)))
      return routed?{destinationsUnavailable:true}:null;
  }
  var hash=function(value){return annalsHash_(AnnalsProduction.serial(value));};
  var context=AnnalsHistoryNarrative.generationContext(edition,hash,AnnalsAuto.sensitiveText,
    AnnalsProduction.HISTORY_REFERENCE_LIMIT);
  if(context&&routed){
    context.editorialReference=AnnalsHistoryNarrative.editorialContinuity(edition,AnnalsAuto.sensitiveText);
    context.destinationContext={baseDigest:state.digest,observances:edition.observances.map(function(o){
      return {id:o.id,heading:o.heading,cadence:o.cadence,digest:hash(o)};
    })};
  }
  return context||(routed?{destinationsUnavailable:true}:null);
}

function annalsDestinationAssessmentSignature_(id,source,attempt,responseText,plan){
  if(!/^[a-f0-9]{64}$/.test(id)||!source||source.sourceId!==id||
    source.senderAuthenticated!==true||source.clubMemberAuthenticated!==true||source.externalContributionAtReceipt!==false||
    !attempt||!attempt.destinationContext||!/^[a-f0-9]{64}$/.test(attempt.historyRequestSha256)||
    !plan||typeof responseText!=='string')return null;
  var serial=AnnalsProduction.serial;
  return annalsPrivateReceiptSignature_({
    sourceId:id,sourceSha256:annalsHash_(serial(source)),attemptSha256:annalsHash_(serial(attempt)),
    requestSha256:attempt.historyRequestSha256,responseSha256:annalsHash_(responseText),plan:plan
  },'annals-destination-assessment-v1');
}

function annalsStoredDestinationAssessment_(folder,id,source,draft){
  if(draft.destinationPlan===undefined)return null;
  var attempt=annalsRead_(folder,'ai-attempt-private.json'), response=annalsRead_(folder,'ai-response-private.json');
  if(!attempt||!AnnalsProduction.knownAttemptModel(attempt.model)||
    !Number.isSafeInteger(attempt.imageInputCount)||attempt.imageInputCount<0||attempt.imageInputCount>3||
    !response||response.model!==attempt.model||response.httpStatus!==200||
    typeof response.responseText!=='string'||response.responseText.length>100000||
    !/^[a-f0-9]{64}$/.test(response.destinationAssessmentSignature))throw new Error('Missing destination assessment proof');
  var parsed=AnnalsProduction.response(JSON.parse(response.responseText),attempt.imageInputCount>0,true,attempt.model);
  var signature=annalsDestinationAssessmentSignature_(id,source,attempt,response.responseText,parsed.destinationPlan);
  if(signature!==response.destinationAssessmentSignature||
    AnnalsProduction.serial(parsed.destinationPlan)!==AnnalsProduction.serial(draft.destinationPlan))
    throw new Error('Destination assessment changed');
  return {plan:parsed.destinationPlan,signature:signature,attempt:attempt,assessment:parsed};
}

function annalsPrepareIntegration_(state,id,source,assessment,assemblyEdition){
  var serial=AnnalsProduction.serial, hash=function(value){return annalsHash_(serial(value));};
  var current=state.current, attempt=assessment.attempt, context=attempt.destinationContext;
  var chapters=current.chapters.slice(), observances=current.observances.slice(), scopes=[], withdrawn=[], covered=[], held=[];
  var sourceText=source.source.subject+'\n'+source.source.excerpt;
  var sourceEligible=assessment.assessment.riskFlags.length===0&&
    ['anecdote','description','other'].includes(assessment.assessment.interpretation.intent)&&
    !/\b(?:correction|retract|withdraw|disagree|misremember|contrary|actually|however|although)\b/i.test(sourceText);
  for(var op of assessment.plan.integrations){
    if(op.destination==='assembly'){
      var change=assessment.assessment.riskFlags.length===0&&assemblyEdition&&
        ['anecdote','description','other'].includes(assessment.assessment.interpretation.intent)&&
        AnnalsLivingHistory.assemblyChange(op,source,assemblyEdition,assessment.separate);
      if(!change){held.push('assembly');continue;}
      var standing=['presentations','traditions'].includes(op.target);
      var target='observance-assembly-'+(standing?'standing':assemblyEdition)+'-'+op.target;
      var oldIndex=observances.findIndex(function(section){return section.id===target;});
      var old=oldIndex<0?null:observances[oldIndex], oldSource=old?.passages[0]?.sources[0];
      var observed=Date.parse(source.source.receivedAt);
      var earlier=Object.values(state.ledger.destinationSources||{}).filter(function(receipt){
        return Array.isArray(receipt.scopes)&&receipt.scopes.some(function(scope){return scope.target===target;});
      });
      // Independent later decisions supersede the displayed value. Delivery order alone is not authority.
      if(earlier.some(function(receipt){return Date.parse(receipt.receivedAt)>observed;}))continue;
      if(!Number.isFinite(observed)||earlier.some(function(receipt){
          return !Number.isFinite(Date.parse(receipt.receivedAt))||Date.parse(receipt.receivedAt)===observed;
        })||old&&!earlier.some(function(receipt){return receipt.scopes.some(function(scope){
          return scope.target===target&&scope.fingerprint===oldSource.fingerprint;
        });})||!old&&observances.length>=40){
        held.push('assembly');continue;
      }
      var passage='source-'+hash({id:id,target:target}).slice(0,24);
      var scope={destination:'observance',target:target,passage:passage};
      var grant=annalsConsentRegistry_().members[source.source.sender.toLowerCase()];
      var fingerprint=annalsPrivateReceiptSignature_({
        scope:scope,sourceSha256:hash(source),grantSha256:hash(grant),assessment:assessment.signature,
        contentSha256:hash(change),previousDigest:state.digest,nextRevision:current.revision+1
      },'annals-destination-source-v1');
      if(!fingerprint){held.push('assembly');continue;}
      var section={id:target,heading:AnnalsPublicDisplay.assemblyTopics[op.target],
        cadence:standing?'Standing Assembly tradition':assemblyEdition+' Assembly',
        passages:[{id:passage,text:change,sources:[{kind:'attested',fingerprint:fingerprint}]}]};
      if(old){
        withdrawn.push({destination:'observance',target:target,passage:old.passages[0].id,fingerprint:oldSource.fingerprint});
        observances[oldIndex]=section;
      }else observances.push(section);
      scopes.push(Object.assign(scope,{fingerprint:fingerprint}));
      continue;
    }
    var text=sourceEligible&&AnnalsLivingHistory.originalClaims([op],source)&&
      AnnalsHistoryNarrative.automaticSentence(op.span,AnnalsAuto.sensitiveText);
    var isHistory=op.destination==='history', sections=isHistory?chapters:observances;
    var index=sections.findIndex(function(section){return section.id===op.target;});
    var previous=index<0?null:sections[index], recorded=isHistory?
      attempt.historyContext.chapterDigests[op.target]:
      context.observances.find(function(o){return o.id===op.target;})?.digest;
    if(!text||!isHistory&&!/\b(?:every|weekly|monthly|annually|customarily|tradition|custom|each (?:year|month|week|meeting|gathering|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))\b/i.test(op.span)||
      previous&&(hash(previous)!==recorded||
      !isHistory&&(op.heading!==previous.heading||op.cadence!==previous.cadence))||
      !previous&&(isHistory||recorded||!annalsNewObservanceSupported_(op)||
        observances.some(function(o){return o.heading.toLowerCase()===op.heading.toLowerCase();}))){
      held.push(op.destination);
      continue;
    }
    var duplicate=previous&&previous.passages.find(function(p){return p.text===text;});
    if(duplicate&&duplicate.sources.some(function(s){return s.kind!=='attested';})){
      covered.push({destination:op.destination,target:op.target,passage:duplicate.id});
      continue;
    }
    if(duplicate&&duplicate.sources.length>=30||
      !duplicate&&previous&&previous.passages.length>=(isHistory?150:30)||!previous&&observances.length>=40){
      held.push(op.destination);
      continue;
    }
    var passageId=duplicate?duplicate.id:'source-'+hash({id:id,destination:op.destination,target:op.target}).slice(0,24);
    var grant=annalsConsentRegistry_().members[source.source.sender.toLowerCase()];
    var scope={destination:op.destination,target:op.target,passage:passageId};
    var fingerprint=annalsPrivateReceiptSignature_({
      scope:scope,sourceSha256:hash(source),grantSha256:hash(grant),assessment:assessment.signature,
      contentSha256:hash(text),previousDigest:state.digest,nextRevision:current.revision+1
    },'annals-destination-source-v1');
    if(!fingerprint||!duplicate&&previous&&previous.passages.some(function(p){return p.id===passageId;})){
      held.push(op.destination);
      continue;
    }
    var passage={id:passageId,text:text,sources:[{kind:'attested',fingerprint:fingerprint}]};
    if(duplicate)sections[index]=Object.assign({},previous,{passages:previous.passages.map(function(p){
      return p===duplicate?Object.assign({},p,{sources:p.sources.concat(passage.sources)}):p;
    })});
    else if(previous)sections[index]=Object.assign({},previous,{passages:previous.passages.concat([passage])});
    else sections.push({id:op.target,heading:op.heading,cadence:op.cadence,passages:[passage]});
    scopes.push(Object.assign(scope,{fingerprint:fingerprint}));
  }
  return {chapters:chapters,observances:observances,scopes:scopes,withdrawn:withdrawn,covered:covered,held:held};
}

function annalsNewObservanceSupported_(op){
  if(!op.target.startsWith('observance-')||op.target==='observance-'||
    !/^[\p{L}\p{N}][\p{L}\p{N} ’'–-]{2,79}$/u.test(op.heading)||
    !/^(?:annual(?:ly)?|monthly|weekly|(?:each|every) (?:[a-z]+ ){0,3}[a-z]+)$/i.test(op.cadence)||
    AnnalsAuto.sensitiveText(op.heading+' '+op.cadence))return false;
  let evidence=' '+op.span.toLowerCase().replace(/[^\p{L}\p{N} ’'–-]+/gu,' ')+' ';
  return evidence.includes(' '+op.heading.toLowerCase()+' ')&&evidence.includes(' '+op.cadence.toLowerCase()+' ');
}

function annalsDestinationLinks_(current,scopes){
  var links=new Set();
  for(var scope of scopes){
    var isHistory=scope.destination==='history', sections=isHistory?current.chapters:current.observances;
    var section=sections.find(function(s){return s.id===scope.target;});
    if(!section||!section.passages.some(function(p){
      return p.id===scope.passage&&(!scope.fingerprint||p.sources.some(function(s){return s.fingerprint===scope.fingerprint;}));
    }))continue;
    var assembly=AnnalsPublicDisplay.assemblyTarget(scope.target);
    links.add(assembly?'https://stammtischbrewery.com/location.html#assembly-'+(assembly.edition==='standing'?'traditions':'plan'):
      'https://stammtischbrewery.com/history.html#'+(isHistory?'history-'+scope.target+'-'+scope.passage:scope.target));
  }
  return Array.from(links);
}

function annalsNotifyIntegratedDestination_(folder,source,links){
  var name='editorial-destination-email-private.json';
  if(!links.length||!annalsOrdinaryPublicationAllowed_(source)||annalsFile_(folder,name))return;
  annalsWriteOnce_(folder,name,{state:'attempted_once',at:new Date().toISOString()});
  try{GmailApp.sendEmail(source.source.sender,'Your Stammtisch contribution is published',
    'These destinations have been verified on the public website:\n'+links.join('\n')+
    '\n\nFor a correction or withdrawal, contact the Club owner.');}
  catch(ignored){/* The single mail attempt is durable. */}
}

function annalsLiveAssemblyEdition_(document){
  var page=annalsHistoryReadPublic_('https://stammtischbrewery.com/location.html');
  if(!AnnalsPublicDisplay.verifiedAssemblyProgramme(document,page))return null;
  return /data-assembly-edition="(20\d\d)"/.exec(page)?.[1]||null;
}

function annalsVerifiedAssemblyScopes_(document,scopes){
  var targets=scopes.map(function(scope){
    return {target:AnnalsPublicDisplay.assemblyTarget(scope.target),action:scope.action};
  }).filter(function(scope){return scope.target;});
  if(!targets.length)return true;
  var current=annalsLiveAssemblyEdition_(document);
  // A signed removal can affect an earlier edition while the live page shows
  // only the current programme. New material still needs its edition live.
  return !!current&&targets.every(function(scope){
    var edition=scope.target.edition;
    return edition==='standing'||edition===current||(scope.action==='withdraw'&&edition<current);
  });
}

function annalsMixedAssemblyLinks_(id,routed){
  if(!routed.links.some(function(link){return link.startsWith('https://stammtischbrewery.com/location.html#assembly-');}))
    return [];
  var state=annalsBoundMaintenanceState_(false),record=(state.ledger.destinationSources||{})[id];
  if(!record||record.assessment!==routed.assessment||record.withdrawn)return [];
  if(!annalsHistoryPublicEdition_(state))return null;
  var edition=annalsLiveAssemblyEdition_(state.current);
  if(!edition)return null; // Temporary live read failure. Leave the mail unreserved.
  var scopes=record.scopes.filter(function(scope){
    var target=AnnalsPublicDisplay.assemblyTarget(scope.target);
    return target&&(target.edition==='standing'||target.edition===edition);
  });
  return annalsDestinationLinks_(state.current,scopes);
}

function annalsAssemblySeparateText_(source,draft,plan,assemblyOps){
  if(!assemblyOps.length||!plan.annals||!plan.annalsEvidence||draft.category==='assembly'||
    source.attachmentManifest?.items.length!==0)return null;
  var body=AnnalsLivingHistory.authoredBody(source.source.excerpt), evidence=plan.annalsEvidence;
  if(/^\s*fwd?:/i.test(source.source.subject))return null;
  var at=body.indexOf(evidence);
  if(at<0||body.indexOf(evidence,at+1)>=0||
    at>0&&!/\r?\n[ \t]*\r?\n[ \t]*$/.test(body.slice(0,at))||
    body.slice(at+evidence.length).trim()&&!/^[ \t]*\r?\n[ \t]*\r?\n/.test(body.slice(at+evidence.length))||
    assemblyOps.some(function(op){return evidence.includes(op.span)||op.span.includes(evidence);})||
    /\b(?:gentlemen.s assembly|annual assembly|sous-chefs?|leftovers game|Friday dinner|Saturday breakfast|Saturday dinner|Sunday breakfast)\b/i.test(evidence)||
    /^(?:that|this|it|the (?:decision|assignment|proposal))\b[^.!?]*(?:not confirmed|not final|no longer|has changed|was a proposal)/i.test(evidence)||
    /\b(?:snacks?|refreshments|leftovers?|programme|running order|customs?|presentations?|PowerPoint|meal assignments?)\b/i.test(evidence))return null;
  var title=typeof draft.title==='string'&&draft.title&&evidence.includes(draft.title)?draft.title:'';
  if(!title&&!['miscellany','quotation'].includes(draft.category)){
    title=evidence.split(/\r?\n/)[0].split(/[.!?](?:\s|$)/)[0].trim();
    if(!title||title.length>160)return null;
  }
  return {subject:title,excerpt:evidence};
}

function annalsRouteDestinations_(folder,id,source,draft){
  var assessment=annalsStoredDestinationAssessment_(folder,id,source,draft);
  if(!assessment)return {annals:true,handled:false};
  var plan=assessment.plan, routeName='destination-disposition-private.json';
  var prior=annalsRead_(folder,routeName);
  var assemblyOps=plan.integrations.filter(function(op){return op.destination==='assembly';});
  var separate=annalsAssemblySeparateText_(source,draft,plan,assemblyOps);
  var integrations=plan.integrations.filter(function(op){
    if(op.destination==='assembly')return true;
    if(!assemblyOps.length&&draft.category!=='assembly')return true;
    var block=source.source[op.field].split(/\r?\n[ \t]*\r?\n/).filter(function(section){return section.includes(op.span);});
    return block.length===1&&!/\b(?:gentlemen.s assembly|annual assembly|sous-chefs?|leftovers game)\b/i.test(block[0])&&
      !assemblyOps.some(function(assembly){return assembly.field===op.field&&block[0].includes(assembly.span);});
  });
  if(draft.category==='assembly'){
    if(!integrations.length&&(plan.annals||plan.integrations.length)){
      if(!annalsDraftRecoveryVerifiedLive_(folder,id))annalsNotifyDraftReady_(folder,'editorial_destination_required',true);
      return {annals:false,handled:true};
    }
    plan={annals:false,integrations:integrations};
  }else if(assemblyOps.length){
    if(plan.annals&&!separate)annalsNotifyDraftReady_(folder,'assembly_mixed_scope_unverified',true);
    plan={annals:!!separate,integrations:integrations};
  }
  if(plan.annals&&AnnalsProduction.requiresEditorialDestination(separate||source.source,draft.category)){
    plan=Object.assign({},plan,{annals:false});
    if(!plan.integrations.length){
      annalsNotifyDraftReady_(folder,'editorial_destination_required',true);
      return {annals:false,handled:true};
    }
  }
  if(!plan.integrations.length){
    if(!plan.annals&&!prior)annalsWriteOnce_(folder,routeName,
      {state:'archived_only',assessment:assessment.signature,at:new Date().toISOString()});
    return {annals:plan.annals,handled:!plan.annals};
  }
  if(prior&&prior.assessment===assessment.signature&&prior.state==='editorial_settled'){
    if(separate&&annalsRead_(folder,'auto-decision-private.json')?.state==='held')
      annalsNotifyIntegratedDestination_(folder,source,prior.links);
    return Object.assign(annalsVerifiedDestinationOutcome_(folder,plan,prior),{annalsProjection:separate});
  }
  if(!annalsOrdinaryPublicationAllowed_(source)||annalsFile_(folder,'quarantine-private.json')||
    annalsFile_(folder,'removal-private.json'))return {annals:false,handled:false};
  annalsOrdinarySourceGate_(source);
  var waiting={annals:!separate&&plan.annals,handled:true};
  var root=annalsRoot_(), pending=annalsRead_(root,'history-pending-private.json');
  if(pending&&pending.state!=='verified_live')return waiting;
  var state=annalsBoundMaintenanceState_(false);
  if(state.current.schemaVersion!==3||!state.current.christischAnnalsRetired)return {annals:false,handled:true};
  var records=state.ledger.destinationSources||{}, stored=records[id];
  var serial=AnnalsProduction.serial;
  if(stored){
    if(stored.assessment!==assessment.signature)return {annals:false,handled:false};
    var proof=annalsRead_(root,'history-live-'+stored.revision+'-private.json');
    if(!proof||!Number.isFinite(Date.parse(proof.verifiedAt))||!annalsHistoryPublicEdition_(state,true))
      return waiting;
    if(!annalsVerifiedAssemblyScopes_(state.current,stored.scopes))return {annals:false,handled:true};
    var links=annalsDestinationLinks_(state.current,stored.scopes.concat(stored.covered));
    if(!separate)annalsNotifyIntegratedDestination_(folder,source,links);
    var outcome={state:'editorial_settled',revision:stored.revision,
      assessment:assessment.signature,held:stored.held,links:links};
    if(separate)outcome.assemblyMixed=true;
    annalsWriteOnce_(folder,routeName,outcome);
    return Object.assign(annalsVerifiedDestinationOutcome_(folder,plan,outcome),{annalsProjection:separate});
  }
  if(!annalsHistoryPublicEdition_(state))return waiting;
  var assembly=assemblyOps.length?annalsLiveAssemblyEdition_(state.current):null;
  if(!assembly&&assemblyOps.length){
    if(Date.now()-Date.parse(source.source.receivedAt)>3600000)
      annalsNotifyDraftReady_(folder,'assembly_page_unverified',true);
    return waiting;
  }
  var projection=annalsPrepareIntegration_(state,id,source,Object.assign({},assessment,{plan:plan,separate:separate}),assembly);
  if(!projection.scopes.length){
    var links=annalsDestinationLinks_(state.current,projection.covered);
    if(links.length&&annalsHistoryReadPublic_('https://stammtischbrewery.com/history.html')!==AnnalsPublicDisplay.historyPage(state.current)+'\n')
      return waiting;
    if(!separate)annalsNotifyIntegratedDestination_(folder,source,links);
    var outcome={state:'editorial_settled',revision:state.current.revision,
      assessment:assessment.signature,held:projection.held,links:links};
    if(separate)outcome.assemblyMixed=true;
    annalsWriteOnce_(folder,routeName,outcome);
    return Object.assign(annalsVerifiedDestinationOutcome_(folder,plan,outcome),{annalsProjection:separate});
  }
  var saved={revision:state.current.revision+1,assessment:assessment.signature,scopes:projection.scopes,
    covered:projection.covered,held:projection.held,receivedAt:source.source.receivedAt};
  var projected=Object.assign(annalsHistoryLedgerProjection_(state.current),{chapters:projection.chapters,observances:projection.observances});
  var review={operation:'integrate-member-destinations',destinations:annalsHistoryDestinationFields_(projected),
    attestedOperations:projection.scopes.map(function(scope){return Object.assign({action:'integrate'},scope);})
      .concat(projection.withdrawn.map(function(scope){return Object.assign({action:'withdraw'},scope);})),
    boundLedger:Object.assign({},state.ledger,projected,{destinationSources:Object.assign({},records,{[id]:saved})})};
  annalsDispatchHistoryRevision_(folder,id,review,3,projected.chapters,3,state.current.revision);
  // Use the existing serialized publisher. The Annals projection is considered
  // independently once this signed dispatch has settled.
  return {annals:false,handled:true};
}

function annalsVerifiedDestinationOutcome_(folder,plan,outcome){
  if(outcome.held.length&&outcome.links.length)
    annalsNotifyDraftReady_(folder,'editorial_destination_unverified',true);
  return {annals:plan.annals,handled:!outcome.held.length||outcome.links.length>0};
}

// A private assessment attestation has a separate domain from entry approvals and dispatches.
function annalsHistoryAssessmentSignature_(id,source,attempt,responseText,proposal){
  if(!/^[a-f0-9]{64}$/.test(id)||!source||source.sourceId!==id||source.senderAuthenticated!==true||
    source.clubMemberAuthenticated!==true||!attempt||typeof attempt.historyRequestSha256!=='string'||
    !/^[a-f0-9]{64}$/.test(attempt.historyRequestSha256))return null;
  var generation=AnnalsHistoryNarrative.bindGeneration(proposal,attempt.historyContext,AnnalsProduction.HISTORY_REFERENCE_LIMIT);
  if(!generation)return null;
  var serial=AnnalsProduction.serial;
  return annalsPrivateReceiptSignature_({
    sourceId:id,sourceSha256:annalsHash_(serial(source)),
    requestSha256:attempt.historyRequestSha256,attemptSha256:annalsHash_(serial(attempt)),
    chapter:proposal.chapter,chapterDigest:generation.chapterDigest,revision:generation.revision,
    responseSha256:annalsHash_(responseText)
  },'annals-history-assessment-v1');
}

function annalsHistoryStoredGeneration_(folder,id,source,proposal){
  var attempt=annalsRead_(folder,'ai-attempt-private.json'), response=annalsRead_(folder,'ai-response-private.json');
  var context=attempt&&attempt.historyContext, serial=AnnalsProduction.serial;
  if(!context||!AnnalsProduction.knownAttemptModel(attempt.model)||!Number.isSafeInteger(attempt.imageInputCount)||
     attempt.imageInputCount<0||attempt.imageInputCount>3||!response||response.model!==attempt.model||
     response.httpStatus!==200||typeof response.responseText!=='string'||response.responseText.length>100000||
     typeof response.historyAssessmentSignature!=='string'||!/^[a-f0-9]{64}$/.test(response.historyAssessmentSignature))return null;
  try{
    var assessed=AnnalsProduction.response(JSON.parse(response.responseText),attempt.imageInputCount>0,false,attempt.model);
    if(serial(assessed.historyNarrative)!==serial(proposal))return null;
    var signature=annalsHistoryAssessmentSignature_(id,source,attempt,response.responseText,assessed.historyNarrative);
    return signature===response.historyAssessmentSignature?
      {revision:context.revision,chapterDigest:context.chapterDigests[proposal.chapter],signature:signature}:null;
  }catch(ignored){return null;}
}

// This prepares the exact source-bound proof for the existing owner review.
// The model supplies suggestions, never factual corroboration or permission.
function annalsHistoryNarrativeReview_(state,id,chapterId,afterId){
  if(typeof AnnalsHistoryNarrative==='undefined'||typeof id!=='string'||!/^[a-f0-9]{64}$/.test(id))
    throw new Error('A staged narrative item is required');
  var f=annalsFolder_(id),source=annalsRead_(f,'source-private.json'),draft=annalsRead_(f,'draft-private.json');
  var proposed=draft&&draft.historyNarrative;
  if(!source||source.sourceId!==id||!proposed||proposed.chapter!==chapterId||
    annalsFile_(f,'quarantine-private.json')||annalsFile_(f,'removal-private.json')||
    !annalsOrdinaryPublicationAllowed_(source)||!Array.isArray(draft.riskFlags)||draft.riskFlags.length||
    !['anecdote','recipe','description','other'].includes(draft.interpretation&&draft.interpretation.intent))
    throw new Error('The composed proposal lacks eligible current evidence');
  annalsOrdinarySourceGate_(source);
  var chapter=state.current.chapters.find(function(c){return c.id===chapterId;});
  var after=chapter?chapter.passages.findIndex(function(p){return p.id===afterId;}):-1;
  var entryId='annal-'+id.slice(0,24);
  if((state.ledger.ownerWithdrawnEntries||{})[entryId]===true||
    (state.ledger.destinationSources||{})[id])
    throw new Error('This contribution was withdrawn from Club History');
  if(after<0||state.current.chapters.some(function(c){
    return c.passages.some(function(p){return AnnalsLivingHistory.fromEntry(p,entryId);});
  }))throw new Error('Select an exact insertion point for an unused narrative source');

  var generation=annalsHistoryStoredGeneration_(f,id,source,proposed);
  var serial=AnnalsProduction.serial, hash=function(value){return annalsHash_(serial(value));};
  if(!generation||generation.revision>state.current.revision||generation.chapterDigest!==hash(chapter)||
    !annalsHistoryPublicEdition_(state))
    throw new Error('Composed History requires current signed chapter context and original prose');

  var original=annalsRead_(f,'approval-private.json');
  var saved=annalsRead_(f,'correction-approval-private.json')||original;
  var blocked=state.ledger.ownerMaintainedSourceVersions||{};
  var digest=saved&&saved.receipt&&saved.receipt.contentSha256;
  if(!saved||saved.publicationState!=='dispatch_accepted'||!saved.entry||!saved.receipt||!saved.publication||
    saved.entry.id!==entryId||saved.receipt.entryId!==entryId||
    blocked[entryId+':'+digest]===true||
    original&&original.receipt&&blocked[entryId+':'+original.receipt.contentSha256]===true||
    !annalsPrivateReceiptValid_(saved.entry,saved.receipt)||
    !AnnalsLivingHistory.supportedClaims(proposed.claims,source,saved.entry))
    throw new Error('Composed History must match exact used and signed Annals evidence');

  var archive=annalsOpeningArchive_();
  var entry=archive.entries.find(function(e){return e.id===entryId;});
  var approval=archive.approvals.find(function(r){return r.entryId===entryId;});
  if(!entry||!approval||!approval.consents||approval.consents.publication!==true||
    approval.contentSha256!==digest||hash(entry)!==digest||
    serial(approval)!==serial(saved.publication)||serial(approval.consents)!==serial(saved.receipt.consents))
    throw new Error('The signed public Annals version changed');
  var portrait=annalsContributorPortrait_(source);
  var portraitAllowed=!!portrait&&portrait===entry.contributorPortrait&&approval.consents.namedAttribution===true;
  var publicSource={kind:'annal',entryId:entryId,digest:digest,label:'Supporting Annals entry',
    portrait:portraitAllowed?portrait:null};
  // The signed chapter has no annotation for existing observations.
  if(proposed.paragraphs.some(function(clauses){
    return clauses.some(function(clause){return clause.kind==='observation';});
  }))throw new Error('A History insertion cannot add an observation to the existing chapter');
  var claimIds=new Set(proposed.paragraphs.flatMap(function(clauses){
    return clauses.flatMap(function(clause){return clause.claims;});
  }));
  if(proposed.claims.some(function(c){return !claimIds.has(c.id);}))
    throw new Error('All proposed evidence, including competing accounts, must be accounted for');
  var claims=proposed.claims.map(function(c){
    return {id:c.id,chapter:chapterId,status:'eligible',order:c.order,dispute:c.dispute,variant:c.variant,
      uncertain:c.uncertain||/\b(?:may|might|possibly|probably|uncertain|around|roughly|approximately|not sure)\b/i.test(c.span),
      poignant:c.poignant,span:c.span,publicSource:publicSource,portraitAllowed:portraitAllowed};
  });
  var evidence={aliases:AnnalsHistoryNarrative.MEMBER_ALIASES,claims:claims};
  var proposal={mode:'revision',chapter:chapterId,
    sections:[{id:chapterId,heading:chapter.heading,paragraphs:proposed.paragraphs}]};
  var reviewedDigest=AnnalsHistoryNarrative.narrativeReviewDigest(state.current,proposal,evidence,hash);
  // A deterministic preview hash is not authority. Existing owner confirmation
  // checks the exact preview and rederives this entire binding before signing.
  var staged=AnnalsHistoryNarrative.stageHistoryNarrative({current:state.current,proposal:proposal,
    evidence:evidence,reviewedDigest:reviewedDigest},hash);
  if(staged.status!=='staged')throw new Error('The candidate does not meet the composed History contract');
  var composed=staged.chapters.find(function(c){return c.id===chapterId;}).passages;
  if(composed.some(function(p){return AnnalsAuto.sensitiveText(p.text);})||
     chapter.passages.length+composed.length>150)throw new Error('Unsafe or oversized History proposal');
  var prefix='narrative-'+hash({id:id,proposal:proposal,digest:digest}).slice(0,24)+'-';
  var passages=chapter.passages.slice();
  passages.splice.apply(passages,[after+1,0].concat(composed.map(function(p,i){
    return Object.assign({},p,{id:prefix+(i+1)});
  })));
  var chapters=state.current.chapters.map(function(c){
    return c===chapter?Object.assign({},c,{passages:passages}):c;
  });
  var consents=annalsConsentRegistry_().members[source.source.sender.toLowerCase()];
  return {chapters:chapters,claims:claims,bindingDigest:hash({reviewedDigest:reviewedDigest,after:afterId,
    source:source,assessedDraft:draft,generation:generation,approvedReceipt:saved.receipt,publicProof:approval,
    consents:consents,ledger:state.ledger})};
}

function annalsHistoryIntakeFolder_(folder,id,state){
  if(!state.history||state.dispatched)return false;
  var retained=(state.history.ledger.destinationSources||{})[id];
  if(retained&&!retained.withdrawn){
    var withdrew=annalsWithdrawDestinationSupport_(folder,id,state,retained);
    if(state.dispatched)return withdrew;
  }
  var current=state.history.current, entryId='annal-'+id.slice(0,24);
  var active=current.chapters.filter(function(c){return c.passages.some(function(p){return AnnalsLivingHistory.fromEntry(p,entryId);});});
  if(!active.length)return false;
  if(annalsFile_(folder,'quarantine-private.json')||annalsFile_(folder,'removal-private.json'))return false;
  var source=annalsRead_(folder,'source-private.json');
  if(!source||source.sourceId!==id)return false;
  var projected=current;
  if(annalsOrdinaryPublicationAllowed_(source)){
    annalsOrdinarySourceGate_(source);
    projected=AnnalsLivingHistory.removeRevokedCredit(current,active,entryId,annalsContributorPortrait_(source));
  }else{
    var chapter=active[0];
    var remaining=chapter.passages.filter(function(p){return !AnnalsLivingHistory.fromEntry(p,entryId);});
    projected=Object.assign({},current,{chapters:current.chapters.flatMap(function(c){
      return c!==chapter?[c]:remaining.length?[Object.assign({},c,{passages:remaining})]:[];
    })});
  }
  if(projected===current)return false;
  state.dispatched=true;
  var review={operation:'standing-consent-history-revocation',
    boundLedger:Object.assign({},state.history.ledger,{chapters:projected.chapters})};
  return annalsDispatchHistoryRevision_(folder,id,review,current.schemaVersion,projected.chapters,
    current.schemaVersion,current.revision).dispatchAccepted===true;
}

function annalsWithdrawDestinationSupport_(folder,id,state,retained){
  var source=annalsRead_(folder,'source-private.json');
  // An unreadable record is not proof of revocation. Existing signed private
  // correction or removal records and the standing consent registry are.
  if(!source||source.sourceId!==id||!annalsOrdinaryMemberSource_(source))return false;
  var correction=annalsRead_(folder,'correction-approval-private.json');
  var removed=annalsFile_(folder,'removal-private.json')||annalsFile_(folder,'quarantine-private.json');
  var corrected=false;
  if(correction&&correction.publicationState==='dispatch_accepted'&&correction.entry&&
    correction.entry.id==='annal-'+id.slice(0,24)&&annalsPrivateReceiptValid_(correction.entry,correction.receipt)){
    var original=annalsRead_(folder,'approval-private.json');
    if(original&&original.entry&&annalsPrivateReceiptValid_(original.entry,original.receipt)){
      var {photo:previousPhoto,photos:previousPhotos,...priorText}=original.entry;
      var {photo:currentPhoto,photos:currentPhotos,...correctedText}=correction.entry;
      corrected=AnnalsProduction.serial(priorText)!==AnnalsProduction.serial(correctedText);
    }
  }
  if(!removed&&!corrected&&annalsOrdinaryPublicationAllowed_(source))return false;
  var current=state.history.current, affected=new Set(retained.scopes.map(function(s){return s.fingerprint;}));
  var present=new Set();
  function strip(sections){
    return sections.flatMap(function(section){
      var changed=false;
      var passages=section.passages.flatMap(function(passage){
        var sources=passage.sources.filter(function(s){
          if(s.kind!=='attested'||!affected.has(s.fingerprint))return true;
          present.add(s.fingerprint);
          changed=true;
          return false;
        });
        return sources.length?[Object.assign({},passage,{sources:sources})]:[];
      });
      return !changed?[section]:
        passages.length?[Object.assign({},section,{passages:passages})]:[];
    });
  }
  var projection={chapters:strip(current.chapters),observances:strip(current.observances),
    christischAnnalsRetired:current.christischAnnalsRetired};
  if(current.annalsRelocations!==undefined)projection.annalsRelocations=current.annalsRelocations;
  if(!present.size)return false;
  var sources=Object.assign({},state.history.ledger.destinationSources,{[id]:Object.assign({},retained,{withdrawn:true})});
  var review={operation:'withdraw-member-destination-support',destinations:annalsHistoryDestinationFields_(projection),
    attestedOperations:retained.scopes.filter(function(s){return present.has(s.fingerprint);}).map(function(scope){
      return Object.assign({action:'withdraw'},scope);
    }),
    boundLedger:Object.assign({},state.history.ledger,projection,{destinationSources:sources})};
  state.dispatched=true;
  return annalsDispatchHistoryRevision_(folder,id,review,3,projection.chapters,3,current.revision).dispatchAccepted===true;
}

function annalsHistoryTickReconcile_(state){
  state.history=null;
  if(annalsProps_().getProperty('ANNALS_HISTORY_PUBLICATION_ENABLED')!=='true'||
    typeof annalsReconcileHistoryLocked_!=='function')return;
  var root=annalsRoot_(),pending=annalsRead_(root,'history-pending-private.json');
  if(pending&&pending.state!=='verified_live'){
    if(pending.state!=='dispatch_accepted'||!pending.review||!pending.review.boundLedger)return;
    var reconciled;
    try{reconciled=annalsReconcileHistoryLocked_();}
    catch(ignored){/* Preserve the accepted attempt for the next verification. */}
    if(!reconciled||reconciled.verified!==true){
      if(pending.review.operation==='integrate-member-destinations')
        annalsNotifyDelayedDestination_(root,pending);
      return;
    }
  }
  // An Annals correction or withdrawal may have already subtracted support
  // from public History. Recover an interrupted write before choosing work.
  state.history=annalsBoundMaintenanceState_(true);
}

function annalsNotifyDelayedDestination_(root,pending){
  var name='history-delay-'+pending.document.revision+'-private.json';
  var at=Date.parse(pending.approval.issuedAt);
  if(!Number.isFinite(at)||Date.now()-at<=86400000||annalsFile_(root,name))return;
  annalsWriteOnce_(root,name,{state:'unverified_after_24h',at:new Date().toISOString()});
  try{GmailApp.sendEmail(annalsProps_().getProperty('ANNALS_OWNER_EMAIL'),'Stammtisch editorial publication still unverified',
    'An accepted signed History or Observances update is still unverified after 24 hours. Check the existing History publisher and Pages runs. Do not repeat the dispatch.');}
  catch(ignored){}
}
