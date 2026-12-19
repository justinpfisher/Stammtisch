import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ageAt, basePoints, multiplierFor, selectionValue, rankedMembers, matchesPick, groupedCommemorations, escapeHtml, pickMarkup, mountCelebration, reconciledClubResults, torontoDayKey, latestPassingInterval, seasonPassingIntervals, chronologyData, passingTiming } from '../celebration.mjs';
import { awardEvents } from '../celebration-awards.mjs';
import { ruleAwardPoints } from '../col-club-state.mjs';

const data = JSON.parse(readFileSync(new URL('../data/celebration.json', import.meta.url), 'utf8'));

const clubState = JSON.parse(readFileSync(new URL('../data/col-club-state.json', import.meta.url), 'utf8'));

test('ordinary source path reconciles all historical points without a second publisher', () => {
  const original=structuredClone(data);
  const correction={...structuredClone(clubState),pointsCorrections:[]};
  const reconciled=reconciledClubResults(data,correction);
  assert.deepEqual(reconciled.members,original.members);
  const recipient=data.members.find(m=>m.picks.some(p=>p.counted));
  const pick=recipient.picks.find(p=>p.counted);
  correction.pointsCorrections.push({seasonYear:data.year,memberId:recipient.id,pickId:pick.id,
    name:pick.name,born:pick.born,points:pick.points+1});
  const revised=reconciledClubResults(data,correction);
  assert.equal(revised.members.find(m=>m.id===recipient.id).score,recipient.score+1);
  assert.deepEqual(data,original,
    'The committed historical source must never be overwritten');
  assert.equal(reconciledClubResults(data,null),data,
    'An unavailable optional Club record must not hide the existing register');
});


test('scoring handles the centenary exception and later penalties', () => {
  assert.equal(basePoints(80), 20);
  assert.equal(basePoints(99), 1);
  assert.equal(basePoints(100), 10);
  assert.equal(basePoints(101), -1);
  assert.equal(basePoints(102), -2);
  assert.equal(basePoints(-1), null);
  assert.equal(basePoints(80.5), null);
});

test('age changes on the birthday and uses the passing date when supplied', () => {
  assert.equal(ageAt('1926-09-20', '2026-09-19'), 99);
  assert.equal(ageAt('1926-09-20', '2026-09-20'), 100);
  assert.equal(ageAt('1926-09-20', '2027-09-20'), 101);
  assert.equal(ageAt('2000-02-29', '2026-02-28'), 25);
  assert.equal(ageAt('2000-02-29', '2026-03-01'), 26);
  assert.equal(ageAt('1946-01-19', '2026-08-25'), 80);
  assert.equal(ageAt(null, '2026-09-19'), null);
});

test('all imported entries reconcile to recorded standings without awarding uncounted values', () => {
  assert.equal(data.members.length, 6);
  assert.ok(data.members.reduce((sum, member) => sum + member.picks.length, 0) >= 300);
  const bonuses = ruleAwardPoints(data);
  for (const member of data.members) {
    assert.equal(member.picks.filter(pick => typeof pick.pick === 'number').length, 50);
    const counted = member.picks.filter(pick => pick.counted).reduce((sum, pick) => sum + pick.points, 0);
    assert.equal(counted + (bonuses.get(member.id) ?? 0), member.score);
  }
  const ranked = rankedMembers(data.members);
  assert.equal(ranked[0].rank, 1);
  assert.ok(ranked.every((member, index) => index === 0 || member.score <= ranked[index - 1].score));
});

test('Dolly has the verified date and earns 20 points exactly once', () => {
  const jamie = data.members.find(m => m.id === 'jamie');
  const dolly = jamie.picks.find(p => p.name === 'Dolly Parton');
  assert.equal(dolly.dateOfPassing, '2026-08-25');
  assert.equal(dolly.needsReview, false);
  assert.equal(basePoints(ageAt(dolly.born, dolly.dateOfPassing)), 20);
  assert.equal(selectionValue(dolly, data.asOf), 20);
  assert.ok(dolly.dateSource.sourceUrl.startsWith('https://www.dollyparton.com/'));
});

test('special allocations are preserved and the same person is commemorated once', () => {
  const keegan = groupedCommemorations(data.members).filter(p => p.name === 'Kevin Keegan');
  assert.equal(keegan.length, 1);
  assert.deepEqual(keegan[0].members.map(m => m.points).sort((a, b) => a - b), [12, 13]);
  assert.equal(keegan[0].members.reduce((sum, m) => sum + m.points, 0), 25);
});

test('unawarded values follow centenary rules and source multipliers', () => {
  const picks = data.members.flatMap(m => m.picks);
  for (const name of ['David Attenborough', 'Mel Brooks']) {
    const pick = picks.find(p => p.name === name && !p.counted);
    assert.ok(pick, name + ' remains a selection in this season');
    assert.equal(selectionValue(pick, data.asOf), basePoints(ageAt(pick.born, data.asOf)) * multiplierFor(pick));
  }
  assert.equal(multiplierFor(picks.find(p => p.name === 'Kid Rock')), 2);
  assert.equal(selectionValue({ born: '1925-01-01', counted: false, pick: 1 }, '2026-09-19'), -2);
});

test('double-point selections survive formula rewrites and pasted values', () => {
  for (const pick of [1, 50]) {
    for (const pointsFormula of [null, '2*ROUNDUP(...)', 'ROUNDUP(...)*2']) {
      const entry = { pick, pointsFormula, points: 40, born: '1946-01-19', counted: false };
      assert.equal(multiplierFor(entry), 2);
      assert.equal(selectionValue(entry, '2026-09-19'), 40);
      assert.ok(matchesPick({ ...entry, name: 'Example' }, '', 'double'));
    }
  }
  for (const member of data.members) {
    assert.ok(member.picks.find(p => p.pick === 1 && multiplierFor(p) === 2));
    assert.ok(member.picks.find(p => p.pick === 50 && multiplierFor(p) === 2));
  }
  assert.equal(multiplierFor({ pick: 2, marker: 'diamond' }), 2);
  assert.equal(multiplierFor({ pick: 2, marker: null }), 1);
});

test('search is accent-insensitive and combines with the commemoration filter', () => {
  assert.ok(matchesPick({ name: 'Beyoncé' }, 'beyonce'));
  assert.ok(matchesPick({ name: 'Vincent D’Onofrio' }, "d'onofrio"));
  assert.ok(!matchesPick({ name: 'Beyoncé' }, 'beyonce', 'commemorations'));
  assert.ok(matchesPick({ name: 'Dolly Parton', dateOfPassing: '2026-08-25' }, 'dolly', 'commemorations'));
  assert.ok(!matchesPick({ name: 'Unclear', needsReview: true }, '', 'unflagged'));
});

test('tied scores share a rank and source strings cannot inject markup', () => {
  assert.deepEqual(rankedMembers([{name:'A',score:10},{name:'B',score:10},{name:'C',score:5}]).map(m => m.rank), [1,1,3]);
  assert.equal(escapeHtml('<img src=x onerror="alert(1)">'), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
});


test('Eva Marie Saint verified passing follows the club record without double-counting', () => {
  const jerome = data.members.find(m => m.id === 'jerome');
  const eva = jerome.picks.find(p => p.name === 'Eva Marie Saint');
  assert.ok(eva, 'Eva remains selection #13 for Jerome');
  assert.equal(eva.pick, 13);
  assert.equal(eva.born, '1924-07-04');
  assert.equal(eva.actualDeathDate, '2026-10-06');
  assert.equal(eva.points, -2);
  assert.equal(ageAt(eva.born, eva.actualDeathDate), 102);
  assert.ok(eva.actualDeathSource.sourceUrl.startsWith('https://www.reuters.com/'));
  assert.ok(matchesPick(eva, 'eva marie', 'commemorations'));
  assert.ok(!matchesPick(eva, '', 'unflagged'));
  const commemorations = groupedCommemorations(data.members);
  assert.equal(commemorations.filter(p => p.name === 'Eva Marie Saint').length, 1);
  const commemoration = commemorations.find(p => p.name === 'Eva Marie Saint');
  assert.equal(commemoration.actualDeathDate, '2026-10-06');
  assert.deepEqual(commemoration.members.map(m => m.name), ['Jerome']);
  // The official total must be the sum of *counted* selections, regardless
  // of whether this revision of the workbook has awarded Eva's penalty.
  assert.equal(jerome.score, jerome.picks.filter(p => p.counted).reduce((n, p) => n + p.points, 0));
  assert.equal(selectionValue(eva, data.asOf), -2);
  const html = pickMarkup(eva, jerome, data);
  assert.match(html, /Reuters report/);
  const event = awardEvents(data).find(x => x.name === 'Eva Marie Saint');
  assert.ok(event);
  if (eva.counted) {
    assert.ok(eva.dateOfPassing, 'scored passing must have a group-recorded date');
    assert.equal(commemoration.dateOfPassing, eva.dateOfPassing);
    assert.match(html, /In remembrance/);
    assert.match(html, /Date recorded by group/);
    assert.match(html, /Points in the standings/);
    assert.ok(!html.includes('Club score pending'));
    assert.equal(event.inSeason, data.asOf >= eva.actualDeathDate);
  } else {
    assert.match(html, /Not yet awarded/);
    if (eva.dateOfPassing) {
      assert.match(html, /Date recorded by group/);
    } else {
      assert.equal(commemoration.dateOfPassing, null);
      assert.match(html, /Club score pending/);
      assert.match(html, /Verified date of death/);
      assert.match(html, /Potential points \(not yet in standings\)/);
    }
  }
});

test('post-snapshot confirmed death can become recorded without duplicate points', () => {
  const copy = structuredClone(data);
  const jerome = copy.members.find(m => m.id === 'jerome');
  const eva = jerome.picks.find(p => p.name === 'Eva Marie Saint');
  const priorCounted = eva.counted;
  const priorScore = jerome.score;
  eva.dateOfPassing = '2026-10-06';
  eva.counted = true;
  eva.points = -2;
  jerome.score = priorScore + (priorCounted ? 0 : -2);
  copy.asOf = '2026-10-07';
  assert.equal(eva.actualDeathDate, '2026-10-06');
  assert.equal(jerome.score, jerome.picks.filter(p => p.counted).reduce((n,p) => n+p.points, 0));
  assert.equal(selectionValue(eva, copy.asOf), -2);
  assert.match(pickMarkup(eva, jerome, copy), /Points in the standings/);
  assert.equal(awardEvents(copy).filter(x => x.name === 'Eva Marie Saint').length, 1);
});


test('the Reaper’s Recess uses Toronto calendar days and the latest dated Club record', () => {
  assert.equal(torontoDayKey(new Date('2026-03-08T04:59:00Z')), '2026-03-07');
  assert.equal(torontoDayKey(new Date('2026-03-08T05:00:00Z')), '2026-03-08');
  const sample = [{ id: 'one', name: 'Member', picks: [
    { name: 'Earlier', born: '1940-01-01', dateOfPassing: '2026-03-06' },
    { name: 'Later', born: '1941-01-01', dateOfPassing: '2026-03-08',
      actualDeathDate: '2026-03-07' },
    { name: 'Future', born: '1942-01-01', actualDeathDate: '2026-03-10' }
  ] }];
  const result = latestPassingInterval(sample, '2026-03-09');
  assert.equal(result.days, 2, 'DST changes do not change calendar-day counts');
  assert.equal(result.date, '2026-03-07', 'verified actual dates precede Club discovery dates');
  assert.equal(result.verified, true);
  assert.equal(latestPassingInterval(sample, '2026-03-07').days, 0);
  assert.equal(latestPassingInterval(sample, '2026-03-05'), null);
  assert.equal(latestPassingInterval([{ id: 'empty', name: 'Member', picks: [] }], '2026-10-31'), null);
  assert.equal(latestPassingInterval(sample, '2026-02-30'), null);
  const recorded = [{ id: 'one', name: 'Member', picks: [
    { name: 'Unverified', born: '1940-01-01', dateOfPassing: '2026-10-30' }
  ] }];
  assert.equal(latestPassingInterval(recorded, '2026-10-31').days, 1);
  assert.equal(latestPassingInterval(recorded, '2026-10-31').verified, false);
  const html = readFileSync(new URL('../celebration.html', import.meta.url), 'utf8');
  assert.match(html, /id="passing-recess"[^>]*hidden/);
  assert.ok(html.indexOf('id="standings"') < html.indexOf('id="passing-recess"'));
});


test('Reaper’s interval comparisons use deduplicated dated deaths, not an invented season-opening death', () => {
  const fixture = { year: 2026, asOf: '2026-10-31', members: [
    { id: 'matt', name: 'Matt', picks: [
      { pick: 1, name: 'First', born: '1960-01-01', dateOfPassing: '2026-02-01' },
      { pick: 2, name: 'Second', born: '1960-01-02', dateOfPassing: '2026-02-03' },
      { pick: 3, name: 'Third', born: '1960-01-03', actualDeathDate: '2026-03-10' }
    ] },
    { id: 'jerome', name: 'Jerome', picks: [
      { pick: 4, name: 'First', born: '1960-01-01', dateOfPassing: '2026-02-01' }
    ] }
  ] };
  const { longest, shortest } = seasonPassingIntervals(fixture, null, '2026-03-12');
  assert.equal(shortest.days, 2);
  assert.equal(shortest.start.person.name, 'First');
  assert.equal(shortest.end.person.name, 'Second');
  assert.equal(longest.days, 35);
  assert.equal(longest.start.person.name, 'Second');
  assert.equal(longest.end.person.name, 'Third');
  assert.equal(longest.ongoing, false);
  assert.equal(longest.end.verified, true);
  const ongoing = seasonPassingIntervals(fixture, null, '2026-06-01').longest;
  assert.equal(ongoing.days, 83);
  assert.equal(ongoing.ongoing, true);
  assert.equal(ongoing.end, null);
  assert.equal(seasonPassingIntervals(fixture, null, '2026-01-31').longest, null);
  assert.equal(seasonPassingIntervals(fixture, null, '2026-01-31').shortest, null);
  assert.equal(seasonPassingIntervals(fixture, null, '2026-02-01').shortest, null);
  assert.equal(seasonPassingIntervals(fixture, null, '2026-02-01').longest.days, 0);
  assert.deepEqual(seasonPassingIntervals(fixture, null, '2026-02-30'), { longest: null, shortest: null });
});

test('shortest dated interval can be same-day, with no invented hour or duplicate-person gap', () => {
  const fixture = { year: 2027, asOf: '2027-02-03', members: [
    { id: 'matt', name: 'Matt', picks: [
      { pick: 1, name: 'One', born: '1960-01-01', dateOfPassing: '2027-02-02' },
      { pick: 2, name: 'Two', born: '1960-01-02', dateOfPassing: '2027-02-02' }
    ] },
    { id: 'ken', name: 'Ken', picks: [
      { pick: 3, name: 'One', born: '1960-01-01', dateOfPassing: '2027-02-02' }
    ] }
  ] };
  const result = seasonPassingIntervals(fixture, null, '2027-02-03');
  assert.equal(result.shortest.days, 0);
  assert.equal(result.shortest.sameDayUnknown, true);
  assert.equal(result.longest.days, 1, 'the ongoing gap can outrun a completed same-day gap');
  assert.equal(result.longest.ongoing, true);
  assert.equal(result.shortest.start.date, '2027-02-02');
  assert.equal(result.shortest.end.date, '2027-02-02');
});

test('intervals count calendar days over leap day and Toronto daylight-saving changes', () => {
  const fixture = (year, a, b) => ({ year, asOf: b, members: [
    { id: 'marc', name: 'Marc', picks: [
      { pick: 1, name: 'First', born: '1950-01-01', actualDeathDate: a },
      { pick: 2, name: 'Second', born: '1950-01-02', actualDeathDate: b }
    ] }
  ] });
  assert.equal(seasonPassingIntervals(fixture(2028, '2028-02-28', '2028-03-01'), null, '2028-03-01').shortest.days, 2);
  assert.equal(seasonPassingIntervals(fixture(2027, '2027-03-13', '2027-03-15'), null, '2027-03-15').shortest.days, 2);
  assert.equal(torontoDayKey(new Date('2027-11-07T04:59:59Z')), '2027-11-07');
  assert.equal(torontoDayKey(new Date('2027-11-08T04:59:59Z')), '2027-11-07');
  assert.equal(torontoDayKey(new Date('2027-11-08T05:00:00Z')), '2027-11-08');
});

test('January 8 p.m. Toronto season handover respects verified times and Club corrections', () => {
  const fixture = { year: 2027, asOf: '2027-01-17', members: [
    { id: 'matt', name: 'Matt', picks: [
      { pick: 1, name: 'Before', born: '1940-01-01', actualDeathDate: '2027-01-15', actualDeathAt: '2027-01-15T19:59:00-05:00' },
      { pick: 2, name: 'After', born: '1940-01-02', actualDeathDate: '2027-01-15', actualDeathAt: '2027-01-15T20:01:00-05:00' },
      { pick: 3, name: 'Next', born: '1940-01-03', dateOfPassing: '2027-01-16' }
    ] }
  ] };
  const regular = seasonPassingIntervals(fixture, null, '2027-01-17');
  assert.equal(regular.shortest.days, 1, 'the death before 8 p.m. belongs to 2026');
  assert.equal(regular.shortest.start.person.name, 'After');
  assert.equal(regular.shortest.end.person.name, 'Next');
  const corrected = seasonPassingIntervals(fixture, { seasonCorrections: [
    { name: 'Before', born: '1940-01-01', diedOn: '2027-01-15', competitionYear: 2027 }
  ] }, '2027-01-17');
  assert.equal(corrected.shortest.days, 0, 'an authoritative GitHub season correction applies');
});

test('Reaper’s comparison excludes disputed dates and future passings, and explains unverified Club dates', () => {
  const fixture = { year: 2027, asOf: '2027-04-01', members: [
    { id: 'matt', name: 'Matt', picks: [
      { pick: 1, name: 'One', born: '1940-01-01', dateOfPassing: '2027-02-01' },
      { pick: 2, name: 'Conflict', born: '1940-01-02', dateOfPassing: '2027-02-02' },
      { pick: 3, name: 'Future', born: '1940-01-03', actualDeathDate: '2027-12-03' }
    ] },
    { id: 'ken', name: 'Ken', picks: [
      { pick: 4, name: 'Conflict', born: '1940-01-02', dateOfPassing: '2027-02-03' }
    ] }
  ] };
  const result = seasonPassingIntervals(fixture, null, '2027-02-04');
  assert.equal(result.shortest, null);
  assert.equal(result.longest.days, 3);
  assert.equal(result.longest.start.verified, false);
  const html = readFileSync(new URL('../celebration.html', import.meta.url), 'utf8');
  for (const id of ['passing-recess-long-days', 'passing-recess-short-days', 'passing-recess-season']) {
    assert.match(html, new RegExp('id="' + id + '"'));
  }
  assert.ok(html.indexOf('id="standings"') < html.indexOf('id="passing-recess"'));
  assert.match(html, /Informational only, not the Droughtmaker award/);
});

function fakeCelebrationDocument() {
  const nodes = new Map();
  const node = () => ({ innerHTML: '', textContent: '', hidden: true, value: '', dataset: {},
    addEventListener() {}, querySelectorAll() { return []; }, setAttribute() {}, focus() {}, scrollIntoView() {} });
  return {
    nodes,
    document: {
      querySelector(selector) {
        if (!nodes.has(selector)) nodes.set(selector, node());
        return nodes.get(selector);
      },
      getElementById() { return null; },
      addEventListener() {}
    }
  };
}

test('register status announces loading then success through the real mount script', async () => {
  const previousDocument = globalThis.document;
  const previousFetch = globalThis.fetch;
  const previousWindow = globalThis.window;
  const fixture = fakeCelebrationDocument();
  globalThis.document = fixture.document;
  globalThis.window = { location: { hash: '' } };
  fixture.document.querySelector('#register-load-status').textContent = 'Loading the Celebration register.';
  let finishRegisterFetch;
  globalThis.fetch = url => {
    if (url === 'data/celebration.json') return new Promise(resolve => { finishRegisterFetch = resolve; });
    if (url === 'data/col-club-state.json') return Promise.resolve({ ok: true, json: async () => structuredClone(clubState) });
    return Promise.resolve({ ok: false, status: 404 });
  };
  try {
    const mounted = mountCelebration();
    assert.equal(fixture.nodes.get('#register-load-status').textContent, 'Loading the Celebration register.');
    finishRegisterFetch({ ok: true, json: async () => structuredClone(data) });
    await mounted;
    assert.equal(fixture.nodes.get('#register-load-status').textContent, 'The Celebration register has loaded.');
    assert.equal(fixture.nodes.get('#passing-recess').hidden, false);
    assert.match(fixture.nodes.get('#passing-recess-short-days').textContent,/^(?:≈?\d+(?:\.\d+)?|Same day|Unresolved)$/);
    assert.ok(Number(fixture.nodes.get('#passing-recess-long-days').textContent) >= 0);
  } finally {
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousFetch === undefined) delete globalThis.fetch;
    else globalThis.fetch = previousFetch;
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
  }
});

test('failed register fetch renders fallback rather than crashing', async () => {
  const previousDocument = globalThis.document;
  const previousFetch = globalThis.fetch;
  const html = readFileSync(new URL('../celebration.html', import.meta.url), 'utf8');
  assert.match(html, /id="register-load-status"[^>]*role="status"[^>]*aria-live="polite"/);
  const selectors = ['#award-leaders', '#draft-benefits', '#standings', '#member-lists', '#commemoration-list'];
  const nodes = Object.fromEntries([...selectors, '#register-load-status'].map(s => [s, { innerHTML: '', textContent: '' }]));
  globalThis.document = { querySelector: s => {
    if (!(s in nodes)) throw new Error('Unexpected fallback selector: ' + s);
    return nodes[s];
  } };
  let request;
  globalThis.fetch = async (...args) => { request = args; throw new Error('offline'); };
  try {
    await mountCelebration();
    assert.equal(request[0], 'data/celebration.json');
    assert.equal(request[1]?.cache, 'no-store');
    for (const selector of selectors) assert.ok(nodes[selector].innerHTML.length, selector);
    assert.match(nodes['#register-load-status'].textContent, /temporarily unavailable.*reload/i);
    assert.match(nodes['#commemoration-list'].innerHTML, /reload the page/i);
  } finally {
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousFetch === undefined) delete globalThis.fetch;
    else globalThis.fetch = previousFetch;
  }
});

test('timing-only confirmed passings update the recess without touching any score, discovery date or season assignment', () => {
  const source={sourceUrl:'https://example.test/report',sourceLabel:'Source report',verifiedOn:'2026-12-02'};
  const evidenceUrls=[source.sourceUrl,'https://news.example.test/report'];
  const records=[
    {...source,evidenceUrls,memberId:'fish',name:'Window Example',born:'1945-01-01',actualDeathDate:'2026-12-01',
      deathTiming:{...source,kind:'reported-window',startAt:'2026-12-01T10:00:00Z',endAt:'2026-12-01T14:00:00Z'}},
    {...source,evidenceUrls,memberId:'marc',name:'Proxy Example',born:'1945-02-01',actualDeathDate:'2026-12-02',
      deathTiming:{...source,kind:'publication-proxy',at:'2026-12-02T05:01:00Z'}}
  ];
  const pending={year:2026,asOf:'2026-12-02',members:records.map(({memberId,name,born},index)=>({
    id:memberId,name:memberId,score:index+1,picks:[{name,born,pick:2,points:0,counted:false,dateOfPassing:null}]
  }))};
  const original=structuredClone(pending);
  const timed=chronologyData(pending,records);
  const a=seasonPassingIntervals(timed,clubState,'2026-12-02').shortest;
  assert.equal(a.start.person.name,'Window Example');
  assert.equal(a.end.person.name,'Proxy Example');
  assert.equal(a.minutes,1021);
  assert.equal(a.estimated,true);
  assert.equal(a.start.timing.kind,'reported-window');
  assert.equal(a.end.timing.kind,'publication-proxy');
  assert.equal(a.end.pending,true);
  assert.equal(latestPassingInterval(timed.members,'2026-12-02').person.name,'Proxy Example');
  assert.deepEqual(pending,original);
  assert.deepEqual(timed.members.map(m=>m.score),original.members.map(m=>m.score));
  assert.ok(timed.members.every(m=>m.picks[0].dateOfPassing===null));
  assert.equal(timed.year,original.year);
});

test('publication proxy does not resolve January season boundary or become a verified time', () => {
  const p={pick:2,name:'Sample',born:'1940-01-01',actualDeathDate:'2027-01-15',
    deathTiming:{kind:'publication-proxy',at:'2027-01-15T22:00:00-05:00',
      sourceUrl:'https://example.test/obituary',sourceLabel:'First report',verifiedOn:'2027-01-16'}};
  assert.equal(passingTiming(p,p.actualDeathDate).kind,'publication-proxy');
  const events=awardEvents({year:2026,asOf:'2027-01-16',members:[{id:'fish',name:'Member',picks:[p]}]});
  assert.equal(events[0].competitionYear,2026);
  assert.equal(events[0].diedAt,null);
  assert.equal(p.actualDeathAt,undefined);
  assert.equal(passingTiming({...p,deathTiming:{...p.deathTiming,at:'2027-01-15T22:00:00'}},p.actualDeathDate),null);
});


test('Briefest Recess compares reported instants in UTC even across different source-local dates',()=>{
  const timing=(at)=>({kind:'reported-time',at,sourceUrl:'https://example.test/report',sourceLabel:'Reported clock time',verifiedOn:'2026-11-12'});
  const fixture={year:2026,asOf:'2026-11-12',members:[{id:'fish',name:'Member',picks:[
    {pick:2,name:'Later',born:'1940-01-01',actualDeathDate:'2026-11-10',deathTiming:timing('2026-11-10T23:00:00Z')},
    {pick:3,name:'Earlier',born:'1940-01-02',actualDeathDate:'2026-11-11',deathTiming:timing('2026-11-11T00:30:00+02:00')}
  ]}]};
  const {shortest,longest}=seasonPassingIntervals(fixture,null,'2026-11-12');
  assert.equal(shortest.start.person.name,'Earlier');
  assert.equal(shortest.end.person.name,'Later');
  assert.equal(shortest.minutes,30);
  assert.equal(shortest.estimated,true);
  assert.equal(longest.days,1);
});
