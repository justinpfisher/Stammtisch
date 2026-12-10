import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createContext, runInContext } from 'node:vm';
import { actualMonthlyFeature } from '../monthly.mjs';
import { assemblyCalendar, assemblyOccurrence, christischOccurrence,
  monthlyOccurrence, monthlySeason, reminderSchedule } from '../observance-schedule.mjs';
import { reminderPlan } from '../scripts/observance-reminder-plan.mjs';
const read = name => readFileSync(new URL('../'+name,import.meta.url),'utf8');
const calendar = read(assemblyCalendar);
const assembly = assemblyOccurrence(calendar);

test('Christisch is part of one monthly feature, with exact notice and start boundaries',()=>{
  assert.equal(monthlySeason('2026-11-18T04:59:59Z').kind,'ordinary');
  assert.equal(monthlySeason('2026-11-18T05:00:00Z').kind,'upcoming');
  assert.equal(actualMonthlyFeature('2026-11-21T00:59:59Z').isoDate,'2026-11-20');
  assert.equal(monthlySeason('2026-11-21T01:00:00Z').kind,'integrated');
  assert.equal(actualMonthlyFeature('2026-11-21T01:00:00Z').isoDate,'2026-12-18');
  assert.equal(actualMonthlyFeature('2026-12-19T00:59:59Z').isoDate,'2026-12-18');
  assert.equal(monthlySeason('2026-12-19T01:00:00Z').kind,'ordinary');
  assert.equal(actualMonthlyFeature('2026-12-19T01:00:00Z').isoDate,'2027-01-15');
  assert.equal(christischOccurrence('2026-12-19T01:00:00Z').isoDate,'2027-12-17');
});

test('Eastern monthly starts and reminder windows follow DST and calendar days',()=>{
  assert.equal(new Date(monthlyOccurrence('2026-10-10').start).toISOString(),'2026-10-17T00:00:00.000Z');
  assert.equal(new Date(monthlyOccurrence('2026-12-10').start).toISOString(),'2026-12-19T01:00:00.000Z');
  const days = reminderSchedule('assembly',assembly).map(s=>new Date(s.opens).toISOString());
  assert.deepEqual(days,['2027-01-05T14:00:00.000Z','2027-01-22T14:00:00.000Z']);
  const summer = assemblyOccurrence(calendar.replace('20270205T140000Z','20270630T130000Z'));
  assert.equal(summer.timeLabel,'9 a.m. ET');
  assert.equal(new Date(reminderSchedule('assembly',summer)[0].opens).toISOString(),'2027-05-30T13:00:00.000Z');
});

test('the same confirmed Assembly edition retains notification identities after a date or year move',()=>{
  const moved = assemblyOccurrence(calendar.replace('20270205T140000Z','20280131T140000Z'));
  assert.equal(moved.isoDate,'2028-01-31');
  assert.deepEqual(reminderSchedule('assembly',moved).map(slot=>slot.id),
    reminderSchedule('assembly',assembly).map(slot=>slot.id));
  assert.equal(assemblyOccurrence(calendar.replace('20270205T140000Z','20270231T140000Z')),null);
  assert.equal(assemblyOccurrence(calendar.replace('END:VEVENT','DTSTART:20270305T140000Z\nEND:VEVENT')),null);
  for (const status of ['TENTATIVE','CANCELLED']) {
    const notConfirmed = calendar.replace('STATUS:CONFIRMED','STATUS:'+status);
    assert.equal(assemblyOccurrence(notConfirmed),null);
    assert.deepEqual(reminderPlan('2027-01-05T14:00:00Z',notConfirmed),[]);
  }
});

test('2026 normal Christisch reminder dates are not replayed by the catch-up',()=>{
  assert.deepEqual(reminderPlan('2026-12-10T16:00:00Z',calendar).map(s=>s.id),[]);
  assert.deepEqual(reminderPlan('2026-12-10T16:00:00Z',calendar,true).map(s=>s.id),['christisch:2026:catch-up']);
  assert.deepEqual(reminderPlan('2026-12-19T01:00:00Z',calendar,true),[]);
  assert.deepEqual(reminderPlan('2027-01-05T13:59:59Z',calendar),[]);
  assert.deepEqual(reminderPlan('2027-01-05T14:00:00Z',calendar).map(s=>s.id),['assembly:2027:month']);
  assert.deepEqual(reminderPlan('2027-01-06T05:00:00Z',calendar),[]);
});

test('the owner editorial preview changes only the two authorized record-based passages',()=>{
  const context = createContext({});
  runInContext(read('scripts/annals/HistoryProduction.gs'),context);
  const statement='Once the pleasure of assembling had been established, there remained the less agreeable business of arranging to do it again. In due course the Club set aside the third Friday of each month, at eight o’clock by the Eastern clock, which in winter stands five hours behind Greenwich. This relieved six calendars of the obligation to enter into fresh negotiations on every occasion.';
  const source={kind:'record',ref:'monthly-stammtisch'};
  const edition={christischAnnalsRetired:true,chapters:[{id:'gatherings',passages:[
    {id:'opening-1',text:statement,sources:[source]},
    {id:'unrelated',text:'The fictional later passage remains.',sources:[{kind:'attested',fingerprint:'a'.repeat(64)}]}
  ]}],observances:[{id:'monthly-observance',passages:[
    {id:'opening',text:'The company assembles on the third Friday of each month at eight o’clock, Toronto time. The calendar, at least, has been relieved of further deliberation.',sources:[source]}
  ]}]};
  context.edition=edition;
  const corrected=JSON.parse(runInContext('JSON.stringify(annalsObservancesEditorial_(edition))',context));
  const expected=structuredClone(edition);
  expected.chapters.find(c=>c.id==='gatherings').passages[0].text=
    expected.chapters.find(c=>c.id==='gatherings').passages[0].text.replace(
      'at eight o’clock by the Eastern clock, which in winter stands five hours behind Greenwich',
      'at eight o’clock Eastern, five hours behind Greenwich in winter');
  expected.observances.find(c=>c.id==='monthly-observance').passages[0].text=
    'The company assembles on the third Friday of each month at eight o’clock, in accordance with the prevailing Eastern Time convention.';
  const {chapters,observances,christischAnnalsRetired}=expected;
  assert.deepEqual(corrected,{chapters,observances,christischAnnalsRetired});
  edition.observances[0].passages[0].text='An unrelated published change.';
  assert.throws(()=>runInContext('annalsObservancesEditorial_(edition)',context),/no longer matches/);
});
