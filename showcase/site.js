'use strict';
const $ = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)];
const fa = (x, o) => new Intl.NumberFormat('fa-IR', o).format(x), plain = x => fa(x, { useGrouping: false });
const latin = s => s.replace(/[۰-۹]/g, c => c.charCodeAt(0) - 1776).replace(/[٠-٩]/g, c => c.charCodeAt(0) - 1632);
const JM = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];
const GM = ['ژانویه', 'فوریه', 'مارس', 'آوریل', 'مه', 'ژوئن', 'ژوئیه', 'اوت', 'سپتامبر', 'اکتبر', 'نوامبر', 'دسامبر'];
const WD = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه'];

// A date is a whole number of days since 1970-01-01. Both calendars convert to it and back.
const div = (a, b) => Math.floor(a / b);
const fromG = (y, m, d) => Date.UTC(y, m - 1, d) / 864e5;
const toG = n => { const d = new Date(n * 864e5); return [d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate()]; };
function fromJ(y, m, d) {
  const j = y + 1595;
  return -355668 + 365 * j + div(j, 33) * 8 + div(j % 33 + 3, 4) + d + (m < 7 ? (m - 1) * 31 : (m - 7) * 30 + 186) - 719528;
}
function toJ(n) {
  let y = toG(n)[0] - 621;
  if (n < fromJ(y, 1, 1)) y--;
  const d = n - fromJ(y, 1, 1);
  return d < 186 ? [y, div(d, 31) + 1, d % 31 + 1] : [y, div(d - 186, 30) + 7, (d - 186) % 30 + 1];
}
const monthDays = (y, m) => (m < 12 ? fromJ(y, m + 1, 1) : fromJ(y + 1, 1, 1)) - fromJ(y, m, 1);
const weekday = n => ((n + 5) % 7 + 7) % 7; // 0 is Saturday
const sayJ = ([y, m, d]) => `${plain(d)} ${JM[m - 1]} ${plain(y)}`, sayG = ([y, m, d]) => `${plain(d)} ${GM[m - 1]} ${plain(y)}`;
const now = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tehran' }).format(new Date()).split('-').map(Number);
const today = fromG(...now), [ty, tm, td] = toJ(today);

// ---- today and the month
const put = (k, t) => { $(`[data-today="${k}"]`).textContent = t; };
put('weekday', WD[weekday(today)]);
put('day', plain(td));
put('month', `${JM[tm - 1]} ${plain(ty)}`);
put('gregorian', sayG(now));
put('hijri', new Intl.DateTimeFormat('fa-IR-u-ca-islamic-umalqura', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(today * 864e5)).replace(/\s*ه.*$/, ''));
document.body.classList.toggle('friday', weekday(today) === 6);
let shown = ty * 12 + tm - 1;
function drawMonth() {
  const y = div(shown, 12), m = shown % 12 + 1, first = fromJ(y, m, 1), count = monthDays(y, m), a = toG(first), b = toG(first + count - 1);
  $('[data-month-name]').textContent = `${JM[m - 1]} ${plain(y)}`;
  const cells = [...Array(weekday(first)).fill(''), ...Array.from({ length: count }, (_, i) => `<span class="cell${first + i === today ? ' now" aria-current="date' : ''}"><b>${plain(i + 1)}</b><small>${plain(toG(first + i)[2])}</small></span>`)];
  let rows = '';
  for (let i = 0; i < cells.length; i += 7) rows += `<tr>${Array.from({ length: 7 }, (_, k) => `<td>${cells[i + k] || ''}</td>`).join('')}</tr>`;
  $('[data-month]').innerHTML = rows;
  $('.month table').setAttribute('aria-label', `${JM[m - 1]} ${plain(y)}، برابر ${GM[a[1] - 1]} تا ${GM[b[1] - 1]}`);
}
all('[data-step]').forEach(b => b.addEventListener('click', () => { shown = +b.dataset.step ? shown + +b.dataset.step : ty * 12 + tm - 1; drawMonth(); }));
drawMonth();

// ---- date fields
const field = {};
all('[data-date]').forEach(box => {
  const id = box.dataset.id, j = box.dataset.date === 'jalali', from = j ? fromJ : fromG, to = j ? toJ : toG;
  box.insertAdjacentHTML('beforeend', `<div class="date"><input id="${id}-d" inputmode="numeric" maxlength="2" aria-label="روز"><select id="${id}-m" aria-label="ماه">${(j ? JM : GM).map((x, i) => `<option value="${i + 1}">${x}</option>`).join('')}</select><input id="${id}-y" inputmode="numeric" maxlength="4" aria-label="سال"></div>`);
  const [d, m, y] = ['d', 'm', 'y'].map(k => $(`#${id}-${k}`));
  field[id] = {
    set(n) { const v = to(n); y.value = plain(v[0]); m.value = v[1]; d.value = plain(v[2]); [d, y].forEach(x => x.removeAttribute('aria-invalid')); },
    get() { // null for a date that does not exist, like 31 Mehr
      const v = [+latin(y.value), +m.value, +latin(d.value)], ok = v[0] >= 1000 && v[0] <= 3000 && Number.isInteger(v[2]) && v[2] > 0, n = ok ? from(...v) : 0, good = ok && to(n).join() === v.join();
      d.setAttribute('aria-invalid', !good);
      return good ? n : null;
    },
    on(f) { box.addEventListener('input', f); },
  };
});
const out = (k, t) => { $(`[data-out="${k}"]`).textContent = t; };
const BAD = 'این تاریخ در تقویم نیست';
function convert(source, target) {
  const n = field[source].get();
  if (n === null) return out('convert', BAD);
  field[target].set(n);
  out('convert', `${WD[weekday(n)]}، ${sayJ(toJ(n))} برابر ${sayG(toG(n))}`);
}
field.cj.set(today);
field.cj.on(() => convert('cj', 'cg'));
field.cg.on(() => convert('cg', 'cj'));
convert('cj', 'cg');

function gap() {
  let a = field.ga.get(), b = field.gb.get();
  if (a === null || b === null) return out('gap', BAD);
  if (a > b) [a, b] = [b, a];
  const [y1, m1, d1] = toJ(a), [y2, m2, d2] = toJ(b);
  let y = y2 - y1, m = m2 - m1, d = d2 - d1;
  if (d < 0) { m--; d += m2 > 1 ? monthDays(y2, m2 - 1) : monthDays(y2 - 1, 12); }
  if (m < 0) { y--; m += 12; }
  const parts = [[y, 'سال'], [m, 'ماه'], [Math.max(0, d), 'روز']].filter(x => x[0]).map(x => `${fa(x[0])} ${x[1]}`).join(' و ');
  out('gap', b === a ? 'هر دو یک روز هستند' : `${fa(b - a)} روز${b - a > 31 ? `، یعنی ${parts}` : ''}`);
}
field.ga.set(fromJ(ty, 1, 1));
field.gb.set(today);
field.ga.on(gap);
field.gb.on(gap);
gap();

// ---- numbers in words
const ONES = ['', 'یک', 'دو', 'سه', 'چهار', 'پنج', 'شش', 'هفت', 'هشت', 'نه', 'ده', 'یازده', 'دوازده', 'سیزده', 'چهارده', 'پانزده', 'شانزده', 'هفده', 'هجده', 'نوزده'];
const TENS = ['', '', 'بیست', 'سی', 'چهل', 'پنجاه', 'شصت', 'هفتاد', 'هشتاد', 'نود'], HUNDREDS = ['', 'صد', 'دویست', 'سیصد', 'چهارصد', 'پانصد', 'ششصد', 'هفتصد', 'هشتصد', 'نهصد'];
const SCALE = ['', ' هزار', ' میلیون', ' میلیارد', ' تریلیون'];
const three = x => [HUNDREDS[div(x, 100)], ...(x % 100 < 20 ? [ONES[x % 100]] : [TENS[div(x % 100, 10)], ONES[x % 10]])].filter(Boolean).join(' و ');
function words(x) {
  if (!x) return 'صفر';
  const parts = [];
  for (let i = 0; x; i++, x = div(x, 1000)) if (x % 1000) parts.unshift(i === 1 && x % 1000 === 1 ? 'هزار' : three(x % 1000) + SCALE[i]);
  return parts.join(' و ');
}
const amount = $('#amount');
function write() {
  const digits = latin(amount.value).replace(/\D/g, '').slice(0, 15), x = +digits;
  amount.value = digits ? fa(x) : '';
  out('words', digits ? words(x) + ' ریال' : 'مبلغ را بنویسید');
  out('toman', x >= 10 ? `${words(div(x, 10))} تومان${x % 10 ? ` و ${words(x % 10)} ریال` : ''}` : '');
}
amount.addEventListener('input', write);
write();

// ---- Persian text
const Z = '\u200c';
const tidy = s => s.replace(/[يى]/g, 'ی').replace(/ك/g, 'ک').replace(/ۀ/g, 'هٔ').replace(/(^|[^\w@./:-])([0-9٠-٩]+(?:[.:/,][0-9٠-٩]+)*)(?![\w@]|[.:/-]\w)/g, (_, a, x) => a + latin(x).replace(/\d/g, c => '۰۱۲۳۴۵۶۷۸۹'[c]))
  .replace(/[ \t]+/g, ' ').replace(/ +([،؛؟.!:»)])/g, '$1').replace(/([،؛؟!])(?=[^\s،؛؟!.»)])/g, '$1 ').replace(/([«(]) +/g, '$1')
  .replace(/(^|[\s«(])(ن?می) (?=[آ-ی])/g, `$1$2${Z}`).replace(/([آ-ی]) (ها|های|هایی|هایم|هایت|هایش)(?=$|[\s.،؛؟!»)])/g, `$1${Z}$2`).replace(/^ +| +$/gm, '');
const raw = $('#raw'), clean = () => out('text', tidy(raw.value) || 'متن را بنویسید');
raw.addEventListener('input', clean);
clean();

all('[data-copy]').forEach(b => b.addEventListener('click', async () => {
  const was = b.textContent, box = $(`[data-out="${b.dataset.copy}"]`);
  try { await navigator.clipboard.writeText(box.textContent); b.textContent = 'کپی شد'; } catch { getSelection().selectAllChildren(box); b.textContent = 'متن انتخاب شد، کپی کنید'; }
  setTimeout(() => { b.textContent = was; }, 1800);
}));
