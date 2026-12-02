import { ageAt, basePoints, distinctionReason } from './celebration-rules.mjs';
export { ageAt, basePoints } from './celebration-rules.mjs';
import { calculateAwards, awardsMarkup, draftMarkup, awardEvents } from './celebration-awards.mjs?v=col-renewal-snapshot-20261021';
import {readClubState,applyPointsCorrections} from './col-club-state.mjs?v=col-renewal-snapshot-20261021';
import {loadOperativeSnapshot} from './col-rules-reader.mjs';
import {verifiedAwardPolicy} from './col-award-policy.mjs?v=col-release-20261020';
import {migrateBaseline} from './col-prospective.mjs';

export function multiplierFor(pick) {
  return pick.pick === 1 || pick.pick === 50 || ['diamond', 'orange'].includes(pick.marker) ? 2 : 1;
}

function actualDeathDate(pick) { return pick.actualDeathDate || pick.dateSource?.dateOfPassing || null; }


const zonedInstant = value => {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)) return null;
  const day = value.slice(0,10);
  if (!Number.isFinite(Date.parse(day)) || new Date(day+'T00:00:00Z').toISOString().slice(0,10) !== day) return null;
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? ms : null;
};
const httpsSource = value => {
  try { const u = new URL(value); return u.protocol==='https:' && !u.username && !u.password; } catch { return false; }
};

// Timing is independent of the actual death date used in scoring. Windows are
// represented by their midpoint solely for the informational interval comparison.
export function passingTiming(record, diedOn) {
  if (!diedOn) return null;
  const exact = zonedInstant(record.actualDeathAt);
  if (exact !== null && record.actualDeathAt.slice(0,10)===diedOn)
    return { kind:'verified-time', ms:exact, start:exact, end:exact };
  const t = record.deathTiming;
  if (!t || !httpsSource(t.sourceUrl) || !t.sourceLabel || !t.verifiedOn) return null;
  if (t.kind==='reported-window') {
    const start=zonedInstant(t.startAt),end=zonedInstant(t.endAt);
    if(start===null||end===null||t.startAt.slice(0,10)!==diedOn||
       end<=start||end-start>86400000||
       !(t.endAt.slice(0,10)===diedOn ||
         (t.endAt.slice(11,16)==='00:00' &&
          Date.parse(t.endAt.slice(0,10))-Date.parse(diedOn)===86400000))) return null;
    return {...t,ms:(start+end)/2,start,end};
  }
  const ms=zonedInstant(t.at);
  if(ms===null)return null;
  if(t.kind==='reported-time' && t.at.slice(0,10)===diedOn)
    return {...t,ms,start:ms,end:ms};
  if(t.kind==='publication-proxy' &&
     Math.abs(ms-Date.parse(diedOn+'T00:00:00Z'))<8*86400000 &&
     Date.parse(t.verifiedOn+'T23:59:59Z')>=ms)
    return {...t,ms,start:ms,end:ms};
  return null;
}

function eventPassingTiming(entries, diedOn) {
  const times=entries.map(p=>passingTiming(p,diedOn)).filter(Boolean);
  if (entries.some(p=>p.actualDeathAt!=null)) {
    const exact=times.filter(t=>t.kind==='verified-time');
    return exact.length===entries.filter(p=>p.actualDeathAt!=null).length &&
      new Set(exact.map(t=>t.ms)).size===1 ? exact[0] : null;
  }
  const reported=times.filter(t=>t.kind.startsWith('reported-'));
  if(reported.length) {
    // Don't silently resolve contradictory reported time windows.
    const start=Math.max(...reported.map(t=>t.start)),end=Math.min(...reported.map(t=>t.end));
    if(start>end)return null;
    return reported.sort((a,b)=>(a.end-a.start)-(b.end-b.start))[0];
  }
  return times.filter(t=>t.kind==='publication-proxy').sort((a,b)=>a.ms-b.ms)[0]??null;
}

function timingLabel(t) {
  if(!t)return 'time unknown';
  if(t.kind==='verified-time')return 'verified death time';
  if(t.kind==='reported-window')return 'reported time window';
  if(t.kind==='reported-time')return 'reported time';
  return 'first-publication proxy';
}

// The already-public, independently checked confirmation record may contain a
// real passing before the scored register can accept a correction. Show it only
// in the informational recess chronology, never in scores or the award model.
export function chronologyData(data, confirmations=[]) {
  const result=structuredClone(data);
  if(!Array.isArray(confirmations))return result;
  for(const c of confirmations) {
    if(!c || !c.actualDeathDate || !c.deathTiming ||
       !Array.isArray(c.evidenceUrls) ||
       new Set(c.evidenceUrls.filter(httpsSource)).size<2 ||
       !passingTiming({deathTiming:c.deathTiming},c.actualDeathDate))continue;
    const member=result.members.find(m=>m.id===c.memberId);
    const picks=member?.picks.filter(p=>p.name===c.name&&p.born===c.born)??[];
    if(picks.length!==1)continue;
    const p=picks[0],prior=actualDeathDate(p);
    if(prior&&prior!==c.actualDeathDate)continue;
    if(!prior && !p.dateOfPassing && !p.counted)p.chronologyPending=true;
    p.actualDeathDate=c.actualDeathDate;
    p.deathTiming=c.deathTiming;
    if(!p.actualDeathSource)p.actualDeathSource={sourceUrl:c.sourceUrl,sourceLabel:c.sourceLabel,verifiedOn:c.verifiedOn};
  }
  return result;
}

export function selectionValue(pick, asOf) {
  if (pick.counted) return pick.points;
  const base = basePoints(ageAt(pick.born, actualDeathDate(pick) || pick.dateOfPassing || asOf));
  return base === null ? pick.points : base * multiplierFor(pick);
}

export function rankedMembers(members) {
  const sorted = [...members].sort((a, b) => b.score - a.score || a.name.localeCompare(b.name));
  let rank = 0;
  return sorted.map((member, index) => {
    if (index === 0 || member.score !== sorted[index - 1].score) rank = index + 1;
    return { ...member, rank };
  });
}

export function normalizeSearch(value) {
  return String(value).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[’‘]/g, "'").trim();
}

export function matchesPick(pick, query = '', status = 'all') {
  if (!normalizeSearch(pick.name).includes(normalizeSearch(query))) return false;
  if (status === 'commemorations') return Boolean(actualDeathDate(pick) || pick.dateOfPassing);
  if (status === 'unflagged') return !actualDeathDate(pick) && !pick.dateOfPassing && !pick.needsReview;
  if (status === 'double') return multiplierFor(pick) === 2;
  return true;
}

export function commemorationAnchor(person) {
  return `commemoration-${normalizeSearch(person.name).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}-${person.born}`;
}

export function groupedCommemorations(members) {
  const groups = new Map();
  for (const member of members) {
    for (const pick of member.picks) {
      if (!actualDeathDate(pick) && !pick.dateOfPassing) continue;
      const key = `${normalizeSearch(pick.name)}:${pick.born}`;
      if (!groups.has(key)) groups.set(key, { ...pick, members: [], timingEntries: [] });
      const current = groups.get(key);
      current.timingEntries.push(pick);
      current.chronologyPending = current.timingEntries.every(p=>p.chronologyPending===true);
      if (!current.dateOfPassing && pick.dateOfPassing) current.dateOfPassing = pick.dateOfPassing;
      if (!actualDeathDate(current) && actualDeathDate(pick)) {
        current.actualDeathDate = actualDeathDate(pick);
        current.actualDeathSource = pick.actualDeathSource || null;
        current.dateSource = pick.dateSource || null;
      }
      groups.get(key).members.push({ id: member.id, name: member.name, points: pick.points, counted: pick.counted });
    }
  }
  const dated = pick => actualDeathDate(pick) || pick.dateOfPassing || '';
  return [...groups.values()].map(p=> {
    const timing=eventPassingTiming(p.timingEntries,actualDeathDate(p));
    const {timingEntries,...rest}=p;
    return {...rest,timing};
  }).sort((a,b)=>dated(b).localeCompare(dated(a)) ||
    (b.timing?.ms??-Infinity)-(a.timing?.ms??-Infinity) || a.name.localeCompare(b.name));
}


/** Count calendar days in Toronto, not elapsed 24-hour periods across DST. */
export function torontoDayKey(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Toronto', year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(now);
  const part = type => parts.find(item => item.type === type).value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

/** Display-only; never affects scores, event creation or notifications.
 * Prefer independently verified death dates, falling back to the Club's
 * recorded date with a visible qualification when the actual date is unknown. */
export function latestPassingInterval(members, todayKey = torontoDayKey()) {
  const utcDay = value => {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const milliseconds = Date.parse(`${value}T00:00:00Z`);
    return Number.isFinite(milliseconds) && new Date(milliseconds).toISOString().slice(0, 10) === value
      ? milliseconds : null;
  };
  const today = utcDay(todayKey);
  if (today === null) return null;
  const entries = groupedCommemorations(members)
    .map(person => ({ person, date: actualDeathDate(person) || person.dateOfPassing,
      verified: Boolean(actualDeathDate(person)) }))
    .filter(({ date }) => { const day = utcDay(date); return day !== null && day <= today; })
    .sort((a, b) => b.date.localeCompare(a.date) ||
      (b.person.timing?.ms??-Infinity)-(a.person.timing?.ms??-Infinity) || a.person.name.localeCompare(b.person.name));
  if (!entries.length) return null;
  const { person, date, verified } = entries[0];
  const sameDay=entries.filter(entry=>entry.date===date);
  const orderUnresolved=sameDay.length>1 &&
    (sameDay.some(entry=>!entry.person.timing) ||
     new Set(sameDay.map(entry=>entry.person.timing?.ms)).size!==sameDay.length);
  return { person, date, verified, days: (today - utcDay(date)) / 86400000,
    orderUnresolved };
}


/** Read-only comparison of CoL passings, separate from the Droughtmaker award.
 * awardEvents provides one person per death and the adopted competition year,
 * including corrected January handover assignments. Never invent an opening
 * death to measure a season's first gap. */
export function seasonPassingIntervals(data, clubState = null, todayKey = torontoDayKey()) {
  const utcDay = value => {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const ms = Date.parse(value + 'T00:00:00Z');
    return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value ? ms : null;
  };
  const today = utcDay(todayKey);
  if (today === null || !Number.isInteger(data?.year) || !Array.isArray(data?.members))
    return { longest: null, shortest: null };
  const passings = awardEvents(data, clubState)
    .filter(event => event.competitionYear === data.year && !event.dateConflict)
    .map(event => ({
      person: { name: event.name, born: event.born },
      date: Number.isFinite(event.diedAt) ? torontoDayKey(new Date(event.diedAt)) : event.at,
      verified: Boolean(event.diedOn),
      timing: eventPassingTiming(event.entries,event.diedOn),
      pending: event.entries.every(p=>p.chronologyPending===true)
    }))
    .filter(({ date }) => { const day = utcDay(date); return day !== null && day <= today; })
    .sort((a, b) => a.date.localeCompare(b.date) ||
      (a.timing?.ms??Infinity)-(b.timing?.ms??Infinity) ||
      a.person.name.localeCompare(b.person.name) || String(a.person.born).localeCompare(String(b.person.born)));
  let longest = null, shortest = null;
  const rank=i=>i.minutes??i.days*1440;
  const compareShortest=interval=>{
    if(!shortest||rank(interval)<rank(shortest))shortest=interval;
  };
  for (let index = 1; index < passings.length; index++) {
    const start = passings[index - 1], end = passings[index];
    const interval = { start, end, ongoing: false,
      days: (utcDay(end.date) - utcDay(start.date)) / 86400000 };
    if (!longest || interval.days > longest.days) longest = interval;
    // Date-only events retain their nominal calendar-day comparison. An
    // unresolved same-day pair is not proof of a zero-minute interval.
    if(!start.timing||!end.timing)compareShortest(
      {...interval,...(interval.days===0?{sameDayUnknown:true}:{})});
  }
  // Compare separately in UTC. A death dated tomorrow in its source locality
  // can actually precede a death dated today elsewhere. Never sort UTC
  // instants by the source-local date first, or change the calendar drought.
  const timed=passings.filter(p=>p.timing).sort((a,b)=>a.timing.ms-b.timing.ms);
  for(let i=1;i<timed.length;i++){
    const start=timed[i-1],end=timed[i];
    const days=Math.abs(utcDay(end.date)-utcDay(start.date))/86400000;
    const minutes=(end.timing.ms-start.timing.ms)/60000;
    const interval={start,end,days,ongoing:false};
    if(minutes===0){
      interval.sameDayUnknown=true;
      // Equal estimates do not prove actual simultaneous passings.
      interval.minutes=0;
    }else{
      interval.minutes=minutes;
      interval.estimated=start.timing.kind!=='verified-time'||end.timing.kind!=='verified-time';
      // A date-only event may fall between these endpoints: retain the
      // candidate interval but describe its order as provisional.
      const lo=Math.min(utcDay(start.date),utcDay(end.date));
      const hi=Math.max(utcDay(start.date),utcDay(end.date));
      if(passings.some(p=>!p.timing&&utcDay(p.date)>=lo&&utcDay(p.date)<=hi))interval.estimated=true;
    }
    compareShortest(interval);
  }
  if (passings.length) {
    const start = passings[passings.length - 1];
    const ongoing = { start, end: null, ongoing: true,
      days: (today - utcDay(start.date)) / 86400000 };
    if (!longest || ongoing.days > longest.days) longest = ongoing;
  }
  return { longest, shortest };
}

export const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

function dateLabel(value, options = {}) {
  if (!value) return 'Not recorded';
  return new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC', ...options }).format(new Date(`${value}T12:00:00Z`));
}

function pointsLabel(points) { return points < 0 ? `−${Math.abs(points)}` : String(points); }
function readableSentence(value) {
  return String(value || '').toLowerCase().replace(/\bcol\b/g, 'CoL').replace(/(^|[.!?]\s+)([a-z])/g, (_, prefix, letter) => prefix + letter.toUpperCase());
}
function safeSourceUrl(value) {
  try { const url = new URL(value); return url.protocol === 'https:' ? escapeHtml(url.href) : '#'; } catch { return '#'; }
}

export function pickMarkup(pick, member, data) {
  const e = escapeHtml;
  const deathDate = actualDeathDate(pick);
  const age = ageAt(pick.born, deathDate || pick.dateOfPassing || data.asOf);
  const value = selectionValue(pick, data.asOf);
  const multiplier = multiplierFor(pick);
  const sourceDiffers = value !== pick.points;
  const hasPassing = Boolean(deathDate || pick.dateOfPassing);
  const status = pick.dateOfPassing ? '<span class="record-status">In remembrance</span>' : deathDate ? '<span class="record-status">Passing verified · Club score pending</span>' : pick.needsReview ? '<span class="record-status">Date to confirm</span>' : '';
  const badge = multiplier === 2 ? '<span class="selection-badge" aria-label="Double-point selection">2×</span>' : '';
  const displayedDate = deathDate || pick.dateOfPassing;
  const meta = hasPassing ? `${e(pick.born?.slice(0, 4))}–${e(displayedDate.slice(0, 4))} <span aria-hidden="true">·</span> ${dateLabel(displayedDate)}` : `Born ${dateLabel(pick.born)} <span aria-hidden="true">·</span> Age ${age ?? '—'}`;
  const source = pick.actualDeathSource || pick.dateSource;
  const dateSource = source ? `<a href="${safeSourceUrl(source.sourceUrl)}" target="_blank" rel="noopener noreferrer">${e(source.sourceLabel)} ↗</a>` : 'The Stammtisch register';
  return `<li><details class="pick-entry${hasPassing ? ' remembered' : ''}">
    <summary><span class="pick-number">${e(pick.pick)}</span><span class="pick-name-block"><span class="pick-name">${e(pick.name)} ${badge}</span><span class="record-meta">${meta}</span>${status}</span><span class="pick-points"><strong>${pointsLabel(value)}</strong><small>${pick.counted ? 'Awarded' : deathDate ? 'Not yet awarded' : 'Value'}</small></span><span class="disclosure-icon" aria-hidden="true">+</span></summary>
    <div class="pick-entry-body"><dl><div><dt>Selected by</dt><dd>${e(member.name)} · ${typeof pick.pick === 'number' ? 'Selection' : 'Entry'} ${e(pick.pick)}</dd></div><div><dt>Date of birth</dt><dd>${dateLabel(pick.born)}</dd></div><div><dt>${pick.dateOfPassing ? 'Date recorded by group' : deathDate ? 'Verified date of death' : 'Age on ' + dateLabel(data.asOf)}</dt><dd>${pick.dateOfPassing ? dateLabel(pick.dateOfPassing) + (deathDate ? ' · Actual death: ' + dateLabel(deathDate) : ' · Actual death date unverified') + ' · Aged ' + age : deathDate ? dateLabel(deathDate) + ' · Group discovery date not yet recorded · Aged ' + age : e(pick.ageText || age)}</dd></div><div><dt>${pick.counted ? 'Points in the standings' : deathDate ? 'Potential points (not yet in standings)' : 'Points at this age'}</dt><dd>${pointsLabel(value)}${multiplier === 2 ? ' · Double-point selection' : ''}</dd></div></dl>
    ${sourceDiffers ? `<p>The club has recorded ${pointsLabel(pick.points)} points. The value above follows the age-at-death rule for the date shown.</p>` : ''}
    ${pick.pick === 'BB' ? '<p>This additional selection is recorded as “BB”.</p>' : ''}
    ${pick.needsReview ? '<p>These points are included in the recorded total; a date of passing is still to be confirmed.</p>' : ''}
    ${hasPassing ? `<p class="record-source">${deathDate ? 'Actual death source: ' + dateSource : 'The group-recorded date is not an independently verified date of death'}.</p>` : ''}
    ${deathDate && !pick.dateOfPassing ? `<p class="record-source">The passing has been verified, but the club has not yet assigned its points.</p>` : ''}
    </div></details></li>`;
}

/** The existing Sheet import plus authenticated GitHub corrections is the
 * sole ordinary publication path. Reuse the deterministic migration without
 * waiting for an unprovisioned parallel signed-numeric publisher. This preserves
 * historical awards; future prospective death awards remain separately gated. */
export function reconciledClubResults(data,clubState) {
  return clubState?migrateBaseline(data,clubState).corrected:applyPointsCorrections(data,clubState);
}

export async function mountCelebration() {
  const loadStatus = document.querySelector('#register-load-status');
  let data;
  try {
    const response = await fetch('data/celebration.json', { cache: 'no-store' });
    if (!response.ok) throw new Error(`Could not load the register (${response.status}).`);
    data = await response.json();
    if (!Array.isArray(data.members) || !data.members.length) throw new Error('The register is empty.');
  } catch (error) {
    loadStatus.textContent = 'The Celebration register is temporarily unavailable. Please reload the page.';
    document.querySelector('#award-leaders').innerHTML = '<p>Award progress is unavailable until the register loads.</p>';
    document.querySelector('#draft-benefits').innerHTML = '<p>Please reload the page to see the draft preview.</p>';
    document.querySelector('#standings').innerHTML = '<p>The standings could not be loaded.</p>';
    document.querySelector('#member-lists').innerHTML = '<p class="load-message">The register is temporarily unavailable. Please reload the page.</p>';
    document.querySelector('#commemoration-list').innerHTML = '<p>Please reload the page to see commemorations.</p>';
    return;
  }
  // GitHub is authoritative for the Club's draft/Protection record and report
  // date corrections. A failed optional read cannot alter Sheet-derived scores.
  let clubState = null;
  try {
    const stateResponse = await fetch('data/col-club-state.json', {cache:'no-store'});
    if (!stateResponse.ok) throw new Error('Club register unavailable');
    clubState = readClubState(await stateResponse.json());
  } catch { /* The imported source remains visible with a clear warning below. */ }
  // Member-authored GitHub corrections take precedence even after a later
  // spreadsheet import. An identity mismatch must NOT silently drop a correction.
  try { data=reconciledClubResults(data,clubState); }
  catch {
    loadStatus.textContent = 'Club corrections could not be reconciled. Standings and draft projections are unavailable.';
    document.querySelector('#standings').innerHTML='<p>Club score corrections need reconciliation before standings can be shown.</p>';
    document.querySelector('#award-leaders').innerHTML='<p>Club score corrections need reconciliation.</p>';
    document.querySelector('#draft-benefits').innerHTML='<p>Draft scoring is unavailable until the Club register matches its recorded selections.</p>';
    document.querySelector('#member-lists').innerHTML='<p class="load-message">The Club record needs reconciliation.</p>';
    return;
  }
  const e = escapeHtml;
  const members = rankedMembers(data.members);
  const renderAwardViews=awards=>{
    const official=awards.officialAwardCards??3;
    document.querySelector('#award-leaders').innerHTML = awardsMarkup({ ...awards, cards:awards.cards.slice(0,official) });
    document.querySelector('#badge-leaders').innerHTML = awardsMarkup({ ...awards, cards:awards.cards.slice(official) });
    document.querySelector('#draft-benefits').innerHTML = draftMarkup(awards);
  };
  renderAwardViews(calculateAwards(data,data.awardSettings??{},{},clubState));
  // Refresh award benefits only after the existing reader admits a fully
  // witnessed rule release. The initial standings never wait for this read.
  loadOperativeSnapshot().then(snapshot=>{
    const policy=verifiedAwardPolicy(snapshot);
    if(policy.oldestDeathSteal||policy.age100PrivilegeEndsAt)renderAwardViews(calculateAwards(data,data.awardSettings??{},policy,clubState));
  }).catch(()=>{});
  document.querySelector('#awards-date').textContent = data.year + ' season · Register updated ' + dateLabel(data.asOf) + '.';
  let selectedMember = 'all';
  let query = '';
  let status = 'all';
  const results = document.querySelector('#member-lists');
  const filters = document.querySelector('#member-filters');
  const search = document.querySelector('#celebrity-search');
  const statusControl = document.querySelector('#status-filter');
  document.querySelector('[data-year]').textContent = data.year;
  document.querySelector('[data-snapshot-date]').textContent = `Register updated ${dateLabel(data.asOf)}.`;
  document.querySelector('#source-date').textContent = clubState
    ? `Club standings as of ${dateLabel(data.asOf)}. Authenticated GitHub corrections take precedence over spreadsheet entries. Newly confirmed passings enter when the Club records their awards.`
    : `The Club correction register could not be loaded. Showing provisional spreadsheet totals as of ${dateLabel(data.asOf)}; recorded member corrections may be missing.`;
  document.querySelector('#standings').innerHTML = members.map(member => `<a class="standing-card" href="#the-lists" data-member-link="${e(member.id)}" aria-label="${e(member.name)}, rank ${member.rank}, ${member.score} points. View full list."><span class="standing-rank">${String(member.rank).padStart(2, '0')}</span><img src="${e(member.avatar)}" width="240" height="240" alt=""><span class="standing-name">${e(member.name)}</span><span class="standing-score">${pointsLabel(member.score)}<small>points</small></span><span class="standing-cta">View list <span aria-hidden="true">↗</span></span></a>`).join('');
  let chronology=data;
  try {
    const response=await fetch('data/celebration-confirmations.json',{cache:'no-store'});
    if(response.ok)chronology=chronologyData(data,await response.json());
  } catch { /* Timing evidence is optional; preserve the scored register. */ }
  const recess = latestPassingInterval(chronology.members);
  if (recess) {
    document.querySelector('#passing-recess-days').textContent = String(recess.days);
    document.querySelector('#passing-recess-unit').textContent = recess.days === 1 ? 'day' : 'days';
    document.querySelector('#passing-recess-date').textContent = recess.verified
      ? (recess.orderUnresolved?`Latest verified passing date: ${dateLabel(recess.date)} · same-day order unresolved.`:`Latest verified passing: ${dateLabel(recess.date)} · ${recess.person.name}${recess.person.timing?' ('+timingLabel(recess.person.timing)+')':''}${recess.person.chronologyPending?' · Club score pending':''}.`)
      : `Latest Club entry: ${dateLabel(recess.date)} (actual date unverified).`;
    const link=document.querySelector('#passing-recess-link');
    if(recess.orderUnresolved){link.href='#commemorations';link.textContent='View commemorations';}
    else if(recess.person.chronologyPending&&httpsSource(recess.person.actualDeathSource?.sourceUrl)){
      link.href=recess.person.actualDeathSource.sourceUrl;
      link.textContent='View verified report';
      link.target='_blank';
      link.rel='noopener noreferrer';
    }else link.href = '#'+commemorationAnchor(recess.person);
    document.querySelector('#passing-recess').hidden = false;
  }

  const intervals = seasonPassingIntervals(chronology, clubState);
  document.querySelector('#passing-recess-season').textContent = data.year + ' season';
  if (intervals.longest) {
    const interval = intervals.longest;
    document.querySelector('#passing-recess-long-days').textContent = String(interval.days);
    document.querySelector('#passing-recess-long-unit').textContent = interval.days === 1 ? 'day' : 'days';
    document.querySelector('#passing-recess-long-detail').textContent = interval.ongoing
      ? 'Since ' + dateLabel(interval.start.date) + ' · ongoing'
      : dateLabel(interval.start.date) + ' – ' + dateLabel(interval.end.date);
  } else {
    document.querySelector('#passing-recess-long-detail').textContent = 'Awaiting a dated passing this season.';
  }
  if (intervals.shortest) {
    const interval = intervals.shortest;
    const count=document.querySelector('#passing-recess-short-days');
    const unit=document.querySelector('#passing-recess-short-unit');
    let qualifier='';
    if(interval.sameDayUnknown) {
      count.textContent=interval.start.date===interval.end.date?'Same day':'Unresolved';unit.textContent='';
      qualifier=' · order and elapsed time unresolved';
    }else if(Number.isFinite(interval.minutes)){
      const hours=interval.minutes>=60;
      const window=interval.start.timing.kind==='reported-window'||interval.end.timing.kind==='reported-window';
      const n=hours?(window?Math.round(interval.minutes/60):Math.round(interval.minutes/60*10)/10):Math.max(1,Math.round(interval.minutes));
      count.textContent=(interval.estimated?'≈':'')+String(n);
      unit.textContent=hours?(n===1?'hour':'hours'):(n===1?'minute':'minutes');
      qualifier=' · '+timingLabel(interval.start.timing)+' / '+timingLabel(interval.end.timing);
      if(interval.estimated)qualifier+=' · provisional order, not confirmed death interval';
    }else{
      count.textContent=String(interval.days);unit.textContent=interval.days===1?'day':'days';
      qualifier=' · calendar dates only (approximate gap)';
    }
    document.querySelector('#passing-recess-short-detail').textContent =
      dateLabel(interval.start.date) + ' – ' + dateLabel(interval.end.date) +
      ' · ' + interval.start.person.name + (interval.sameDayUnknown?' / ':' → ') + interval.end.person.name +
      qualifier+(interval.start.pending||interval.end.pending?' · Club score pending':'');
  } else {
    document.querySelector('#passing-recess-short-detail').textContent = 'Awaiting two distinct dated passings.';
  }
  if (intervals.longest && !recess) document.querySelector('#passing-recess').hidden = false;
  filters.innerHTML = [{ id: 'all', name: 'Everyone' }, ...members].map(member => `<button type="button" data-member="${e(member.id)}" aria-pressed="${member.id === 'all'}">${e(member.name)}</button>`).join('');
  document.querySelector('#register-controls').hidden = false;

  function renderLists() {
    let matches = 0;
    let visibleMembers = 0;
    const filtered = selectedMember !== 'all' || query.trim() || status !== 'all';
    results.innerHTML = members.filter(member => selectedMember === 'all' || selectedMember === member.id).map(member => {
      const picks = member.picks.filter(pick => matchesPick(pick, query, status));
      if (!picks.length) return '';
      matches += picks.length;
      visibleMembers++;
      const extra = member.picks.some(pick => pick.pick === 'BB');
      return `<details class="member-register" id="list-${e(member.id)}"${filtered ? ' open' : ''}><summary><img src="${e(member.avatar)}" width="48" height="48" alt=""><span class="member-register-name">${e(member.name)}<small>${filtered ? `${picks.length} matching ${picks.length === 1 ? 'entry' : 'entries'}` : '50 selections' + (extra ? ' + 1 BB entry' : '')}</small></span><span class="member-register-score">${pointsLabel(member.score)} <small>points</small></span><span class="disclosure-icon" aria-hidden="true">+</span></summary><ul class="pick-list">${picks.map(pick => pickMarkup(pick, member, data)).join('')}</ul></details>`;
    }).join('');
    if (!matches) results.innerHTML = '<div class="no-results"><h3>No matching selections</h3><p>Try another name, choose Everyone, or reset the filters.</p></div>';
    document.querySelector('#results-count').textContent = `${matches} ${matches === 1 ? 'entry' : 'entries'} across ${visibleMembers} ${visibleMembers === 1 ? 'member' : 'members'}${filtered ? '' : ' · Open a member’s list to see all selections'}.`;
    for (const button of filters.querySelectorAll('button')) button.setAttribute('aria-pressed', String(button.dataset.member === selectedMember));
  }
  filters.addEventListener('click', event => {
    const button = event.target.closest('[data-member]');
    if (!button) return;
    selectedMember = button.dataset.member;
    renderLists();
  });
  search.addEventListener('input', () => { query = search.value; renderLists(); });
  statusControl.addEventListener('change', () => { status = statusControl.value; renderLists(); });
  document.querySelector('#reset-filters').addEventListener('click', () => {
    selectedMember = 'all'; query = ''; status = 'all'; search.value = ''; statusControl.value = 'all'; renderLists();
  });
  document.addEventListener('click', event => {
    const link = event.target.closest('[data-member-link]');
    if (!link) return;
    selectedMember = link.dataset.memberLink;
    query = ''; status = 'all'; search.value = ''; statusControl.value = 'all'; renderLists();
    document.querySelector('#lists-title').focus({ preventScroll: true });
  });
  renderLists();
  document.querySelector('#commemoration-list').innerHTML = groupedCommemorations(members).map(person => {
    const death = actualDeathDate(person);
    const displayed = death || person.dateOfPassing;
    const source = person.actualDeathSource || person.dateSource;
    const clubDate = person.dateOfPassing ? dateLabel(person.dateOfPassing) : 'Not yet recorded';
    const timing = death
      ? `Verified date of death: ${dateLabel(death)} · Club discovery date: ${clubDate}`
      : `Group recorded: ${dateLabel(person.dateOfPassing)} · Actual death date unverified`;
    const memberLinks = person.members.map(member =>
      `<a href="#the-lists" data-member-link="${e(member.id)}">${e(member.name)}<span>${pointsLabel(member.points)} ${member.counted ? 'points awarded' : 'potential points (not yet awarded)'} <span aria-hidden="true">↗</span></span></a>`).join('');
    const note = death && !person.dateOfPassing
      ? '<p class="record-source">Independently verified; the club register has not yet recorded this passing or awarded the resulting points.</p>' : '';
    const sourceLink = source?.sourceUrl
      ? `<a class="verified-date" href="${safeSourceUrl(source.sourceUrl)}" target="_blank" rel="noopener noreferrer">${e(source.sourceLabel || 'Supporting source')} ↗</a>` : '';
    return `<article class="commemoration-card" id="${e(commemorationAnchor(person))}" tabindex="-1"><div class="commemoration-topline"><span>${e(person.born?.slice(0, 4))}—${e(displayed.slice(0, 4))}</span><span>Aged ${ageAt(person.born, displayed)}</span></div><h3>${e(person.name)}</h3><p class="commemoration-date">${e(timing)}</p>${note}<div class="commemoration-members">${memberLinks}</div>${sourceLink}</article>`;
  }).join('') || '<p>No commemorations have been recorded yet.</p>';
  if (window.location.hash.startsWith('#commemoration-')) {
    const target = document.getElementById(window.location.hash.slice(1));
    target?.scrollIntoView({ block: 'start' });
    target?.focus({ preventScroll: true });
  }
  document.querySelector('#distinctions').innerHTML = data.distinctions.map(item => `<article><h3>${e(readableSentence(item.name))}</h3><p>${e(readableSentence(distinctionReason(item)))}</p>${item.imageIdea ? `<details><summary>Button illustration idea <span aria-hidden="true">+</span></summary><p>${e(readableSentence(item.imageIdea))}</p></details>` : ''}</article>`).join('');
  loadStatus.textContent = clubState
    ? 'The Celebration register has loaded.'
    : 'The Celebration register has loaded, but the Club correction record is unavailable.';
}

if (typeof document !== 'undefined') mountCelebration();

