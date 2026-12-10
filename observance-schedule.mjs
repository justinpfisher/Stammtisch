/** The public clubhouse calendar, shared by the site and hosted reminders. */
const EASTERN_ZONE = 'America/Toronto';
const DAY_MS = 86_400_000;
const easternFormat = new Intl.DateTimeFormat('en-CA', {
  timeZone: EASTERN_ZONE, year: 'numeric', month: 'numeric', day: 'numeric',
  hour: 'numeric', minute: 'numeric', hourCycle: 'h23',
});
const dateFormat = new Intl.DateTimeFormat('en-CA', {
  weekday: 'long', month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC',
});

function easternParts(time) {
  return Object.fromEntries(easternFormat.formatToParts(time).filter(p => p.type !== 'literal')
    .map(p => [p.type, Number(p.value)]));
}

function calendarDate({ year, month, day }) {
  return new Date(Date.UTC(year, month - 1, day));
}

function dayOf(time) {
  const { year, month, day } = easternParts(time);
  return { year, month, day };
}

// Club times (9 a.m. and 8 p.m.) are clear of the overnight clock transitions.
function easternInstant(date, hour) {
  const { year, month, day } = date;
  const nominal = Date.UTC(year, month - 1, day, hour);
  const local = easternParts(nominal);
  const offset = Date.UTC(local.year, local.month - 1, local.day, local.hour, local.minute) - nominal;
  return nominal - offset;
}

function formatOccurrence(date, start, timeLabel) {
  const calendar = calendarDate(date);
  return { start, isoDate: calendar.toISOString().slice(0, 10),
    displayDate: dateFormat.format(calendar), timeLabel };
}

export function thirdFridayDay(year, month) {
  if (!Number.isInteger(year) || !Number.isInteger(month) || month < 1 || month > 12) {
    throw new RangeError('Expected a calendar year and a month from 1 to 12');
  }
  const weekday = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
  return 1 + ((5 - weekday + 7) % 7) + 14;
}

function thirdFriday(year, month) {
  const day = thirdFridayDay(year, month);
  const date = { year, month, day };
  return formatOccurrence(date, easternInstant(date, 20), '8 p.m. ET');
}

function nextMonthly(time, includeStartedToday = false) {
  const { year, month, day } = dayOf(time);
  const gathering = thirdFriday(year, month);
  if (gathering.start > time || includeStartedToday && day === thirdFridayDay(year, month)) {
    return gathering;
  }
  return month === 12 ? thirdFriday(year + 1, 1) : thirdFriday(year, month + 1);
}

export function monthlyOccurrence(now = new Date()) {
  const time = new Date(now).getTime();
  return Number.isFinite(time) ? nextMonthly(time) : null;
}

export function monthlyCalendarDay(now = new Date()) {
  const time = new Date(now).getTime();
  if (!Number.isFinite(time)) return null;
  const gathering = nextMonthly(time, true);
  const daysRemaining = Math.round(
    (Date.parse(gathering.isoDate) - calendarDate(dayOf(time)).getTime()) / DAY_MS);
  return { ...gathering, daysRemaining, isToday: daysRemaining === 0 };
}

export function christischOccurrence(now = new Date()) {
  const time = new Date(now).getTime();
  if (!Number.isFinite(time)) return null;
  const { year } = dayOf(time);
  const gathering = thirdFriday(year, 12);
  return time < gathering.start ? gathering : thirdFriday(year + 1, 12);
}

function previousMonth({year, month, day}) {
  const origin = new Date(Date.UTC(year, month - 2, 1));
  const days = new Date(Date.UTC(year, month - 1, 0)).getUTCDate();
  return { year: origin.getUTCFullYear(), month: origin.getUTCMonth() + 1, day: Math.min(day, days) };
}

const calendarValue = date => calendarDate(date).getTime();

export function monthlySeason(now = new Date()) {
  const christisch = christischOccurrence(now);
  if (!christisch || calendarValue(dayOf(new Date(now))) <
      calendarValue(previousMonth(dayOf(christisch.start)))) return { kind: 'ordinary' };
  const monthly = monthlyOccurrence(now);
  return { kind: monthly.start === christisch.start ? 'integrated' : 'upcoming', christisch };
}

// The published calendar file is the source for the confirmed one-off Assembly.
export const assemblyCalendar = 'assembly-2027.ics';
export function assemblyOccurrence(calendar) {
  const events = [...String(calendar).matchAll(/^BEGIN:VEVENT\r?\n([\s\S]*?)^END:VEVENT\r?$/gm)];
  if (events.length !== 1) return null;
  const event = events[0][1];
  const statuses = [...event.matchAll(/^STATUS:([A-Z]+)\r?$/gm)];
  if (statuses.length !== 1 || statuses[0][1] !== 'CONFIRMED') return null;
  const matches = [...event.matchAll(/^DTSTART:(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z\r?$/gm)];
  if (matches.length !== 1) return null;
  const [year, month, day, hour, minute, second] = matches[0].slice(1).map(Number);
  const start = Date.UTC(year, month - 1, day, hour, minute, second);
  if (new Date(start).toISOString() !== matches[0][1]+'-'+matches[0][2]+'-'+matches[0][3]+'T'+matches[0][4]+':'+matches[0][5]+':'+matches[0][6]+'.000Z') return null;
  const local = easternParts(start);
  const timeLabel = (local.hour % 12 || 12) + (local.minute ? ':'+String(local.minute).padStart(2, '0') : '') +
    (local.hour < 12 ? ' a.m. ET' : ' p.m. ET');
  const editions = [...event.matchAll(/^UID:assembly-(20\d\d)@stammtischbrewery\.com\r?$/gm)];
  if (editions.length !== 1) return null;
  return {...formatOccurrence(local, start, timeLabel), edition: Number(editions[0][1])};
}

let assemblyRead;
export function readAssemblyCalendar() {
  assemblyRead ??= fetch(assemblyCalendar)
    .then(response => response.ok ? response.text() : '')
    .then(assemblyOccurrence)
    .catch(() => null);
  return assemblyRead;
}

/** Reminder identities use a season and slot, so moving an event cannot replay a used slot. */
export function reminderSchedule(id, occurrence) {
  const occurrenceDay = dayOf(occurrence.start);
  const twoWeeks = new Date(calendarDate(occurrenceDay).getTime() - 14 * DAY_MS);
  return [
    ['month', previousMonth(occurrenceDay)],
    ['fortnight', { year: twoWeeks.getUTCFullYear(), month: twoWeeks.getUTCMonth()+1, day: twoWeeks.getUTCDate() }],
  ].map(([slot,date]) => ({
    id: id+':'+(occurrence.edition??occurrenceDay.year)+':'+slot,
    opens: easternInstant(date, 9), closes: easternInstant(date, 23)+3_600_000,
  }));
}

const nextDateProviders = {
  'monthly-observance': now => monthlyOccurrence(now),
  'assembly-observance': async now => {
    const assembly = await readAssemblyCalendar();
    return assembly && assembly.start > now ? assembly : null;
  },
  christisch: now => christischOccurrence(now),
};
function mountDates(root) {
  const cards = [...root.querySelectorAll('.club-observance')];
  let firstUpdate = true;
  const update = async () => {
    const now = new Date();
    const dated = await Promise.all(cards.map(async card => {
      const provider = Object.hasOwn(nextDateProviders, card.id) && nextDateProviders[card.id];
      return {card, next: provider ? await provider(now) : null};
    }));
    dated.sort((a, b) =>
      Number(a.card.id === 'celebration-of-life-observance') - Number(b.card.id === 'celebration-of-life-observance') ||
      (a.next?.start ?? Number.MAX_VALUE) - (b.next?.start ?? Number.MAX_VALUE));
    const target = firstUpdate && root.querySelector(':target');
    firstUpdate = false;
    const focused = document.activeElement;
    dated.forEach(({card, next}, index) => {
      if (root.children[index] !== card) root.insertBefore(card, root.children[index]);
      const dateLine = card.querySelector('.observance-next');
      if (!dateLine) return;
      dateLine.hidden = !next;
      if (next) {
        const time = dateLine.querySelector('time');
        time.dateTime = new Date(next.start).toISOString();
        time.textContent = next.displayDate+' · '+next.timeLabel;
      }
    });
    if (root.contains(focused) && document.activeElement !== focused) focused.focus({preventScroll: true});
    if (target) target.scrollIntoView();
  };
  update();
  const timer = setInterval(update, 60_000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) update(); });
  window.addEventListener('pagehide', () => clearInterval(timer), { once: true });
}
if (typeof document !== 'undefined') {
  const grid = document.querySelector('.observances-grid');
  if (grid) mountDates(grid);
}
