/** The next third-Friday gathering. The venue is confirmed privately. */
import { monthlyCalendarDay, monthlyOccurrence, monthlySeason } from './observance-schedule.mjs';
export { thirdFridayDay } from './observance-schedule.mjs';

function remainingCountdown(next, now) {
  if (!next) return null;
  const minutes = Math.max(0, Math.ceil((next.start - new Date(now).getTime()) / 60_000));
  return { days: Math.floor(minutes / 1440), hours: Math.floor((minutes % 1440) / 60),
    minutes: minutes % 60, isToday: next.isToday };
}

export function monthlyCountdown(now = new Date()) {
  return remainingCountdown(monthlyCalendarDay(now), now);
}

export function nextMonthlyGathering(now = new Date()) {
  const next = monthlyCalendarDay(now);
  if (!next) return null;
  const { isoDate, displayDate, daysRemaining, isToday } = next;
  return { isoDate, displayDate, daysRemaining, isToday };
}

export function actualMonthlyFeature(now = new Date()) {
  const ordinary = monthlyCalendarDay(now);
  if (!ordinary) return null;
  const season = monthlySeason(now);
  if (season.kind === 'integrated' || ordinary.isoDate.slice(5,7) === '12' && new Date(now) >= ordinary.start) {
    return monthlyOccurrence(now);
  }
  return ordinary;
}

function mountMonthlyGathering() {
  const root = document.querySelector('[data-monthly-gathering]');
  if (!root) return;
  const caption = root.querySelector('[data-monthly-caption]');
  const note = root.querySelector('.monthly-countdown-note');
  const dateText = root.querySelector('[data-monthly-date]');
  const feature = root.querySelector('[data-monthly-feature]');
  const ordinaryTitle = root.querySelector('[data-monthly-title]');
  const festiveTitle = root.querySelector('[data-christisch-title]');
  const festiveLabel = root.querySelector('[data-christisch-label]');
  const countdown = root.querySelector('.monthly-countdown');
  const compact = root.querySelector('[data-christisch-upcoming]');
  const particulars = root.querySelector('[data-christisch-particulars]');
  const update = () => {
    const now = new Date();
    const season = monthlySeason(now);
    const next = actualMonthlyFeature(now);
    const parts = remainingCountdown(next, now);
    if (!next || !parts) return;
    dateText.dateTime = new Date(next.start).toISOString();
    dateText.textContent = next.displayDate;
    for (const unit of ['days','hours','minutes']) {
      root.querySelector('[data-monthly-'+unit+']').textContent =
        String(parts[unit]).padStart(unit === 'days' ? 1 : 2, '0');
    }
    const festive = season.kind === 'integrated';
    ordinaryTitle.hidden = festive;
    festiveTitle.hidden = !festive;
    festiveLabel.hidden = !festive;
    feature.classList.toggle('monthly-feature--christisch', festive);
    compact.hidden = season.kind !== 'upcoming';
    particulars.hidden = !festive;
    if (!compact.hidden) {
      const date = compact.querySelector('time');
      date.dateTime = new Date(season.christisch.start).toISOString();
      date.textContent = season.christisch.displayDate;
    }
    const started = next.isToday && now.getTime() >= next.start;
    const gathering = festive ? 'Christisch' : 'the next Stammtisch';
    note.textContent = started ? 'Stammtisch has begun · 8 p.m. ET' : 'Until we convene · 8 p.m. ET';
    countdown.setAttribute('aria-label', 'Time until '+gathering+' at 8 p.m. ET');
    caption.textContent = started ? 'Stammtisch has begun. The start is 8 p.m. ET.' :
      parts.days+' days, '+parts.hours+' hours, and '+parts.minutes+' minutes until '+gathering+' at 8 p.m. ET.';
  };
  update();
  const timer = setInterval(update, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) update(); });
  window.addEventListener('pagehide', () => clearInterval(timer), { once: true });
}

if (typeof document !== 'undefined') mountMonthlyGathering();
