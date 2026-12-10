import { readAssemblyCalendar } from './observance-schedule.mjs';

/** Round up partial minutes so the countdown never reaches zero early. */
export function countdownParts(target, now = Date.now()) {
  const remaining = target - now;
  if (!Number.isFinite(remaining)) return null;
  if (remaining <= 0) return { days: 0, hours: 0, minutes: 0, convened: true };
  const minutes = Math.ceil(remaining / 60_000);
  return {
    days: Math.floor(minutes / 1440),
    hours: Math.floor((minutes % 1440) / 60),
    minutes: minutes % 60,
    convened: false,
  };
}

async function mountAssembly() {
  const root = document.querySelector('[data-countdown]');
  const dates = document.querySelectorAll('[data-assembly-date]');
  if (!dates.length) return;
  const assembly = await readAssemblyCalendar();
  if (!assembly) return;
  const target = assembly.start;
  for (const date of dates) {
    const time = document.createElement('time');
    time.dateTime = new Date(target).toISOString();
    time.textContent = assembly.displayDate+(date.hasAttribute('data-assembly-with-time') ? ' · '+assembly.timeLabel : '');
    const link = date.querySelector('a');
    if (link) link.replaceChildren(time);
  }
  const time = document.querySelector('[data-assembly-time]');
  if (time) time.textContent = 'Assembly begins at '+assembly.timeLabel;
  const seal = document.querySelector('[data-assembly-seal]');
  if (seal) {
    const month = new Intl.DateTimeFormat('en-CA',{month:'long',timeZone:'UTC'});
    const [year,,day] = assembly.isoDate.split('-');
    seal.children[0].textContent = month.format(new Date(assembly.isoDate));
    seal.children[1].textContent = day;
    seal.children[2].textContent = year;
    seal.hidden = false;
  }
  if (!root) return;
  const digits = root.querySelector('[data-countdown-digits]');
  const status = root.querySelector('[data-countdown-status]');
  let timer;
  const update = () => {
    const parts = countdownParts(target);
    if (!parts) return;
    if (parts.convened) {
      digits.hidden = true;
      status.classList.remove('sr-only');
      status.textContent = 'The Annual Gentlemen’s Assembly has convened.';
      root.querySelector('[data-countdown-label]').textContent = 'The appointed hour';
      clearInterval(timer);
      return;
    }
    digits.hidden = false;
    status.classList.add('sr-only');
    for (const unit of ['days', 'hours', 'minutes']) {
      root.querySelector(`[data-unit="${unit}"]`).textContent = unit === 'days'
        ? String(parts[unit]) : String(parts[unit]).padStart(2, '0');
    }
    // Readable equivalent without repeated screen-reader announcements.
    status.textContent = `${parts.days} days, ${parts.hours} hours, and ${parts.minutes} minutes until the Assembly.`;
  };
  update();
  if (Date.now() < target) timer = setInterval(update, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) update(); });
}

if (typeof document !== 'undefined') mountAssembly();
