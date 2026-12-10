import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { assemblyCalendar, assemblyOccurrence, christischOccurrence, reminderSchedule } from '../observance-schedule.mjs';

export function reminderPlan(now, calendar, catchUp = false) {
  const time = new Date(now).getTime();
  if (!Number.isFinite(time)) return [];
  const christisch = christischOccurrence(time);
  const assembly = assemblyOccurrence(calendar);
  const christischText = 'Bring a wrapped article from your own possessions. Permitted expenditure: $0.00.';
  const events = [
    { id: 'christisch', occurrence: christisch, anchor: 'christisch',
      title: 'Christisch approaches', extra: christischText },
    { id: 'assembly', occurrence: assembly, anchor: 'assembly-observance',
      title: 'The Annual Gentlemen’s Assembly approaches', extra: '' },
  ];
  if (catchUp) {
    if (christisch.isoDate !== '2026-12-18' || time < Date.parse('2026-12-10T05:00:00Z')) return [];
    return [{ id: 'christisch:2026:catch-up', opens: Date.parse('2026-12-10T05:00:00Z'),
      closes: christisch.start, starts: christisch.start, title: events[0].title,
      anchor: events[0].anchor, text: 'Friday, December 18, at 8 p.m. ' + christischText }];
  }
  return events.flatMap(event => {
    const occurrence = event.occurrence;
    if (!occurrence || occurrence.start <= time) return [];
    const text = occurrence.displayDate+' · '+occurrence.timeLabel+'.'+(event.extra?' '+event.extra:'');
    return reminderSchedule(event.id, occurrence)
      .filter(slot => time >= slot.opens && time < slot.closes)
      .map(slot => ({...slot, starts: occurrence.start, title: event.title, anchor: event.anchor, text,
        ...(event.id==='assembly'?{calendarFile:assemblyCalendar}:{})}));
  });
}

if (process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url) {
  const calendar = readFileSync(new URL('../'+assemblyCalendar,import.meta.url),'utf8');
  process.stdout.write(JSON.stringify(reminderPlan(Date.now(), calendar, process.argv[2]==='catch-up')));
}
