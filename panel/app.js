'use strict';
const $ = s => document.querySelector(s);
const view = $('#view'), toast = $('#toast');
let lang = localStorage.lang === 'fa' ? 'fa' : 'en';
const L = (fa, en) => lang === 'fa' ? fa : en;
let data = null, failed = null, timer, busy = false, token = '', testing = false, scanning = false, siteKind = 'showcase', logs = '', dirty = false;
const picked = {};
let shown = '', details = ''; // the user whose details are open, and their page

// ---------------------------------------------------------------- words
const WEB = ['ws', 'xhttp']; // need a domain, work behind Cloudflare
const NAME = { reality: 'Reality', ws: 'WebSocket', xhttp: 'XHTTP', hysteria: 'Hysteria2', wireguard: 'WireGuard', shadowsocks: 'Shadowsocks' };
const method = k => k.endsWith('6') ? `${method(k.slice(0, -1))} <bdi>IPv6</bdi>` : k === 'reverse' ? L('معکوس', 'Reverse') : `<bdi>${NAME[k] || esc(k)}</bdi>`;
const ABOUT = {
  reality: () => L('شبیه باز کردن یه سایت معمولیه. اول اینو امتحان کن', 'Looks like a visit to an ordinary site. First choice'),
  xhttp: () => L('روش تازه‌تر و پایدارتر پشت کلودفلر، مثل باز کردن یه سایت معمولی', 'The newer way behind Cloudflare, looks like ordinary web requests'),
  ws: () => L('از پشت کلودفلر رد می‌شه، حتی اگه آی‌پی سرور فیلتر شده باشه', 'Also works behind Cloudflare, even when the server IP is blocked'),
  hysteria: () => L('برای اینترنت ضعیف و پر از قطعی', 'For weak lines with packet loss'),
  wireguard: () => L('ساده و سریع، با برنامهٔ خودش', 'The simplest way on iPhone and Mac'),
  shadowsocks: () => L('سبکه و بیشتر برنامه‌ها پشتیبانیش می‌کنن', 'Light, works in most apps'),
};
const PATH = {
  reality: () => L('شبیه ترافیک یه سایت معمولی', 'Looks like a normal site on port 443'),
  xhttp: () => L('مثل Reality، برای وقتی اتصال‌های طولانی قطع می‌شن', 'Same disguise, split into small requests'),
  hysteria: () => L('با UDP، سریع روی اینترنت ضعیف', 'UDP, fast on weak lines'),
  reverse: () => L('سرور خارج به ایران وصل می‌شه، برای وقتی خروجی ایران بسته‌ست', 'The foreign server dials Iran, for when outgoing traffic is blocked'),
};
const SITE = { youtube: () => L('یوتیوب', 'YouTube'), telegram: () => L('تلگرام', 'Telegram'), instagram: () => L('اینستاگرام', 'Instagram'), x: () => L('ایکس', 'X') };
const esc = s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const n = (x, d = 0) => new Intl.NumberFormat(lang === 'fa' ? 'fa-IR' : 'en-US', { maximumFractionDigits: d }).format(x);
const ltr = s => `<bdi dir="ltr" class="num">${esc(s)}</bdi>`;
const ms = x => `<span class="num">${n(x)} ${L('میلی‌ثانیه', 'ms')}</span>`;
function size(b) {
  const u = L(['بایت', 'کیلوبایت', 'مگابایت', 'گیگابایت', 'ترابایت'], ['B', 'KB', 'MB', 'GB', 'TB']);
  let i = 0;
  while (b >= 1000 && i < 4) { b /= 1024; i++; } // GB as phones and VPN apps count it
  return n(i > 2 ? Math.floor(b * 100) / 100 : b, [0, 0, 1, 2, 2][i]) + ' ' + u[i];
}
function span(sec) {
  const m = Math.max(1, Math.round(sec / 60));
  return m < 60 ? n(m) + L(' دقیقه', ' min') : m < 1440 ? n(Math.round(m / 60)) + L(' ساعت', ' h') : n(Math.round(m / 1440)) + L(' روز', ' d');
}
const ago = t => span(Date.now() / 1000 - t) + L(' پیش', ' ago');

const MARK = '<svg viewBox="0 0 28 20" aria-hidden="true"><path d="M5 15C9 15 9 5 14 5s5 10 9 10" fill="none" stroke="currentColor" stroke-width="2.5"/><circle cx="4" cy="15" r="4" fill="currentColor"/><circle cx="24" cy="15" r="4" fill="currentColor"/></svg>';
const brand = `<p class="brand">${MARK}<bdi>AlirewaPanel</bdi></p>`;
const mark = (ok, text) => `<span class="mark ${ok ? 'ok' : 'bad'}">${icon(ok ? 'yes' : 'no')}${text}</span>`;
const themeTool = () => { const t = document.documentElement.dataset.theme === 'dark' ? L('تم روشن', 'Light theme') : L('تم تیره', 'Dark theme'); return `<button type="button" data-tool="theme" title="${t}" aria-label="${t}">${icon('theme')}</button>`; };
const tools = () => `<div class="prefs"><button type="button" data-tool="lang" lang="${L('en', 'fa')}">${icon('lang')}<span>${L('English', 'فارسی')}</span></button>${themeTool()}</div>`;
function speak(to) {
  lang = to;
  document.documentElement.lang = lang;
  document.documentElement.dir = L('rtl', 'ltr');
}

// ---------------------------------------------------------------- talking to the server
function say(text) {
  toast.textContent = text;
  if (toast.showPopover) { if (toast.matches(':popover-open')) toast.hidePopover(); toast.showPopover(); } // above an open popup
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), 3500);
}
function copyText(text) {
  const ok = () => say(L('کپی شد', 'Copied')), no = () => prompt(L('این متن رو کپی کن', 'Copy this text'), text);
  navigator.clipboard ? navigator.clipboard.writeText(text).then(ok, no) : no();
}
class Refused extends Error { constructor(text) { super(text.en); this.text = text; } }
async function call(path, body) {
  let r;
  try {
    r = await fetch('api/' + path, body === undefined ? {} :
      { method: 'POST', headers: { 'Content-Type': body instanceof File ? 'application/octet-stream' : 'application/json', 'X-Panel': '1' }, body: body instanceof File ? body : JSON.stringify(body) });
  } catch {
    throw new Refused({ fa: 'این پنل الان جواب نمی‌ده. پنل اون یکی سرور رو باز کن.', en: 'This panel does not answer now. Open the panel on the other server.' });
  }
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) { login(); throw new Refused({ fa: '', en: '' }); }
  if (!r.ok) throw new Refused(j.error && j.error.fa ? j.error : { fa: 'سرور جواب نداد. دوباره امتحان کن.', en: 'The server did not answer' });
  return j;
}
function login() {
  popup.close();
  question.close();
  data = null;
  $('#app').hidden = true;
  const box = $('#login');
  box.hidden = false;
  speak('en'); // the language of the panel comes back after signing in
  box.innerHTML = `<form class="card" id="login-form">${brand}<h1>${L('ورود به پنل', 'Sign in')}</h1>
    <div class="field"><label for="user">${L('نام کاربری', 'Username')}</label><input id="user" name="user" dir="ltr" autocomplete="username" autocapitalize="none" required></div>
    <div class="field"><label for="pw">${L('رمز عبور', 'Password')}</label><input id="pw" name="password" type="password" dir="ltr" autocomplete="current-password" required></div>
    <p class="error" role="alert" hidden></p><button class="btn btn--primary">${L('ورود', 'Sign in')}</button>
    </form><div class="tools"><div class="prefs">${themeTool()}</div></div>`;
  $('#user').focus();
}
async function refresh() {
  if (busy) return;
  try {
    data = await call('state');
    failed = null;
  } catch (e) {
    if (!e.message) return;
    failed = e.text;
  }
  $('#login').hidden = true;
  $('#app').hidden = false;
  if (!document.activeElement.matches('input, textarea') && !dirty) draw(); // never redraw under typing
}

// ---------------------------------------------------------------- pieces
const iran = () => data.servers.find(s => s.role === 'iran');
const foreign = () => data.servers.filter(s => s.role === 'foreign');
const flag = s => s.place ? `<img class="flag" src="/assets/flags/${esc(s.country.toLowerCase())}.svg" width="20" height="20" alt="">` : '';
// A server is called by its country. The id is added when two are in the same one.
const title = s => flag(s) + (s.place ? esc(L(...s.place)) : s.single ? L('سرور من', 'My server') : s.role === 'iran' ? L('ایران', 'Iran') : L('خارج', 'Foreign')) + (s.role !== 'iran' && foreign().filter(x => x.country === s.country).length > 1 ? ` <bdi>${esc(s.id)}</bdi>` : '');
const titleOf = id => { const s = data.servers.find(x => x.id === id); return s ? title(s) : `<bdi>${esc(id)}</bdi>`; };
const known = s => s.machine !== undefined;
const error = '<p class="error" role="alert" hidden></p>';
const away = s => `<p class="note">${s.age === null ? L('این سرور هنوز وصل نشده', 'No word from this server yet') : L('آخرین بار ', 'Last seen ') + (s.age ? span(s.age) : '') + L(' پیش وصل بود', ' ago')}</p>`;
const sum = pid => data.servers.filter(known).reduce((a, s) => {
  const u = s.usage[pid];
  return u ? { total: a.total + u.up + u.down, seen: Math.max(a.seen, u.seen), online: a.online || (s.online && u.online) } : a;
}, { total: 0, seen: 0, online: false });
const testButton = () => `<button class="btn" data-act="test"${testing ? ' disabled' : ''}>${testing ? spin + L('در حال تست', 'Testing') : L('تست دوباره', 'Test again')}</button>`;
function best(t) {
  const up = t.paths.filter(p => p.ms !== null);
  return t.mode === 'auto' ? up.sort((a, b) => a.ms - b.ms)[0] : t.paths.find(p => p.tag === t.mode);
}
// How users connect: through Iran, straight to the foreign servers, or both.
const ROUTE = {
  both: { name: () => L('هر دو', 'Both'), about: () => L('برنامه هر دو راه رو داره و خودش یا کاربر انتخاب می‌کنه', 'Apps get both ways and can switch between them'), ask: () => L('هر دو راه باز باشه؟', 'Offer both ways?'), warn: () => L('لینک اشتراک هر دو راه رو می‌ده. لینک‌ها عوض نمی‌شن.', 'The subscription lists both ways. No link changes.') },
  iran: { name: () => L('از ایران', 'Through Iran'), about: () => L('پایدارتره، ولی ترافیک سرور ایران رو مصرف می‌کنه', 'Steadier, but it uses traffic of the Iran server'), ask: () => L('همه از ایران وصل بشن؟', 'Move everyone to the Iran server?'), warn: () => L('لینک اشتراک فقط سرور ایران رو می‌ده. لینک‌ها عوض نمی‌شن.', 'The subscription lists only the Iran server. No link changes.') },
  direct: { name: () => L('مستقیم', 'Direct'), about: () => L('ترافیک سرور ایران مصرف نمی‌شه، ولی آی‌پی سرور خارج باید باز باشه', 'Uses no traffic of the Iran server, but the foreign IP must be reachable'), ask: () => L('همه مستقیم وصل بشن؟', 'Move everyone to the direct way?'), warn: () => L('سرور ایران دیگه کاربرها رو رد نمی‌کنه و اتصال‌های الانش قطع می‌شه. لینک‌ها عوض نمی‌شن، ولی لینک اشتراک توی برنامه باید یه بار به‌روز بشه.', 'The Iran server stops carrying users and its open connections end. No link changes, but apps need to update the subscription once.') },
};
// Right after a start the panel knows nothing yet. That is "loading", not "down".
const young = sec => data.age !== undefined && data.age < sec;
const waiting = s => !known(s) && s.age === null && young(90);
const sk = (w = 72) => `<span class="sk sk--${w}" aria-hidden="true"></span>`;
const spin = '<span class="spin" aria-hidden="true"></span>';
// What the last test, made from inside Iran, says about one way.
function routeTest(mode) {
  const ir = iran(), t = ir && known(ir) ? ir.test : { at: 0, protocols: [] };
  const all = t.protocols.filter(x => mode === 'both' || (x.from === 'iran') === (mode === 'iran')), up = all.filter(x => x.ms !== null);
  return { at: t.at, all: all.length, good: !t.at || up.length, up: up.length, ms: up.length ? Math.min(...up.map(x => x.ms)) : null };
}
function routeCard() {
  const at = iran().test && iran().test.at;
  return `<section class="card"><div class="head"><div class="stack"><h2>${L('مسیر اتصال کاربرها', 'User route')}</h2><p class="note">${L('هر وقت خواستی عوضش کن. لینک کاربرها ثابت می‌مونه.', 'Change it any time. User links stay the same.')}${at ? ' ' + L('تست از داخل سرور ایران، ', 'Tested from inside the Iran server, ') + ago(at) + '.' : ''}</p></div>${testButton()}</div>
    <div class="paths">${Object.entries(ROUTE).map(([k, r]) => { const t = routeTest(k), on = data.route === k; return `<button type="button" class="path"${on ? '' : ` data-act="ask" data-what="route" data-mode="${k}" aria-haspopup="dialog"`} aria-pressed="${on}"><span class="stack"><strong>${r.name()}</strong><span class="small">${r.about()}</span></span><span>${k === 'both' || !t.at || !t.all ? '' : t.up ? `${n(t.up)}${L(' از ', ' of ')}${n(t.all)}${L(' وصل، ', ' work, ')}${ms(t.ms)}` : `<span class="bad">${L('وصل نشد', 'Nothing works')}</span>`}</span></button>`; }).join('')}</div>
    <p class="small">${L('این تست از دیتاسنتر ایرانه. روی اینترنت گوشی ممکنه فرق کنه.', 'This test runs in an Iranian data center. A phone network can behave differently.')}</p></section>`;
}
// The domain of a server still points to the address it had before.
const moved = () => data.servers.filter(s => known(s) && s.online && s.dns === false).map(s => `<p class="callout callout--warn">${ltr(s.domain)}${L(' هنوز به آی‌پی این سرور وصل نیست. توی DNS، رکورد A رو بذار روی ', ' does not point to this server. In your DNS, set its A record to ')}${ltr(s.host)}</p>`).join('');
function health() {
  const ir = iran(), out = foreign();
  if (ir && waiting(ir)) return ['wait', L('داریم وضعیت سرورها رو می‌گیریم', 'Getting the state of the servers'), ''];
  if (ir && data.route === 'direct') return ['ok', L('کاربرها مستقیم وصل می‌شن', 'Users connect directly'), L('مسیر مستقیم روشنه و سرور ایران کاربری رد نمی‌کنه. از بخش تانل عوضش کن.', 'The direct route is on and the Iran server carries nobody. Change it under Tunnel.')];
  if (ir && known(ir) && ir.online) {
    const t = ir.tunnel;
    if (!t.servers.length) return ['warn', L('سرور خارج نداری', 'No foreign server'), L('سایت‌های فیلتر باز نمی‌شن. توی بخش تانل، توکن سرور خارج رو اضافه کن.', 'Filtered sites stay closed. Add the foreign server token under Tunnel.')];
    if (t.exit === 'direct') return ['warn', L('تانل خاموشه', 'Tunnel is off'), L('سرور ایران الان با اینترنت ایران کار می‌کنه و فیلترینگ رو رد نمی‌کنه.', 'The Iran server uses Iranian internet directly, so filtering stays.')];
    if (!t.checked) return ['wait', L('داریم تونل رو چک می‌کنیم', 'Checking the tunnel'), ''];
    if (t.exit_ip) return ['ok', L('تانل وصله', 'Tunnel is connected'), ''];
    return ['bad', L('تانل قطعه', 'Tunnel is down'), L('هیچ مسیری جواب نمی‌ده. فعلاً از لینک‌های مستقیم استفاده کن.', 'No path answers. Try the “Direct” links.')];
  }
  if (ir) return ['bad', L('سرور ایران در دسترس نیست', 'The Iran server is not visible from here'), L('اتصال مستقیم به سرور خارج همچنان کار می‌کنه.', 'Direct connections to the foreign server keep working.')];
  if (out[0].single) return ['ok', L('سرور آماده‌ست', 'The server is ready'), L('کاربرها مستقیم به همین سرور وصل می‌شن.', 'Users connect straight to this server.')];
  return ['ok', L('سرور خارج آماده‌ست', 'The foreign server is ready'), L('چون سرور ایران نداری، کاربرها مستقیم به همین سرور وصل می‌شن.', 'Without an Iran server, users connect straight to this one.')];
}
function routeLine() {
  const ir = iran(), out = foreign(), count = data.people.filter(p => sum(p.id).online).length;
  const stop = (i, a, b, cls = '') => `<div class="stop ${cls}"><span>${icon(i)}</span><strong>${a}</strong><small class="small">${b}</small></div>`;
  const wire = (cls = '', text = '') => `<div class="wire ${cls}"><span>${text}</span></div>`;
  let h = stop('phone', L('کاربران', 'Users'), count ? n(count) + L(' نفر وصل', ' online') : young(15) ? sk() : L('کسی وصل نیست', 'nobody online'), count ? 'stop--on' : '');
  if (!ir || data.route === 'direct') return `<div class="route">${h}${wire('wire--on')}${stop('server', title(out[0]), ltr(out[0].host), 'stop--on')}${wire('wire--on')}${stop('globe', L('اینترنت آزاد', 'Freedom'), L('باز', 'open'), 'stop--on')}</div>`;
  const t = known(ir) ? ir.tunnel : null, live = ir.online && t, wait = waiting(ir) || (live && !t.checked);
  h += wire(live ? 'wire--on' : wait ? 'wire--wait' : 'wire--off') + stop('server', title(ir), ltr(ir.host), live ? 'stop--on' : wait ? '' : 'stop--off');
  if (live && (t.exit === 'direct' || !t.servers.length)) return `<div class="route">${h}${wire('wire--on')}${stop('globe', L('اینترنت ایران', 'Iranian internet'), L('فیلترشده', 'filtered'))}</div>`;
  const p = live && t.exit_ip ? best(t) : null, good = live && t.exit_ip;
  const end = (good && out.find(s => p && s.id === p.server)) || out[0] || { host: t ? t.servers[0].ip : '' };
  if (wait) return `<div class="route" aria-busy="true">${h}${wire('wire--wait', L('در حال بررسی', 'checking'))}${stop('server', end.id ? title(end) : L('خارج', 'Foreign'), ltr(end.host))}${wire('wire--wait')}${stop('globe', L('اینترنت آزاد', 'Freedom'), sk())}</div>`;
  return `<div class="route">${h}${wire(good ? 'wire--on' : 'wire--off', p ? `${method(p.method)}${p.ms ? L('، ', ', ') + ms(p.ms) : ''}` : good ? '' : L('قطع', 'down'))}${stop('server', end.id ? title(end) : L('خارج', 'Foreign'), ltr(end.host), good || data.me !== 'iran' ? 'stop--on' : '')}${wire(good ? 'wire--on' : 'wire--off')}${stop('globe', L('اینترنت آزاد', 'Freedom'), good ? L('باز', 'open') : L('قطع', 'down'), good ? 'stop--on' : 'stop--off')}</div>${p ? `<p class="route-note small">${L('مسیر فعال: ', 'Active path: ')}${method(p.method)}${p.ms ? L('، ', ', ') + ms(p.ms) : ''}</p>` : ''}`;
}
function gauge(label, pct, extra) {
  if (pct === null) return `<div class="gauge" aria-busy="true"><span class="sk sk--ring" aria-hidden="true"></span><strong>${label}</strong>${sk()}</div>`;
  const c = 2 * Math.PI * 42;
  return `<div class="gauge${pct >= 90 ? ' gauge--full' : pct >= 75 ? ' gauge--high' : ''}"><svg viewBox="0 0 100 100" role="img" aria-label="${label} ${n(pct)}${L('٪', '%')}"><circle class="track" cx="50" cy="50" r="42"/>
    <circle class="fill" cx="50" cy="50" r="42" transform="rotate(-90 50 50)" stroke-dasharray="${Math.max(0.1, c * pct / 100).toFixed(1)} ${c.toFixed(1)}"/><text x="50" y="50">${n(pct)}${L('٪', '%')}</text></svg>
    <strong>${label}</strong><span class="small num">${extra}</span></div>`;
}
// The free traffic of the month. ArvanCloud counts what a server receives, by the Iranian month.
function month(s) {
  const m = s.traffic && s.traffic.month;
  if (!m || (!m.free && s.role !== 'iran')) return null;
  const at = d => Date.parse(d) / 1000, now = Date.now() / 1000, all = m.free * 2 ** 30, days = (now - at(m.from > m.since ? m.from : m.since)) / 86400;
  return { ...m, all, part: all ? m.in / all : 0, left: Math.max(1, Math.ceil((at(m.until) - now) / 86400)), ahead: days >= 2 ? m.in + m.in / days * (at(m.until) - now) / 86400 : null, late: m.from > m.since };
}
const DAY = () => new Intl.DateTimeFormat(L('fa-IR-u-ca-persian', 'en-GB'), { day: 'numeric', month: 'long', timeZone: 'UTC' });
function quota(s) {
  const m = month(s);
  if (!m) return '';
  const edit = `<button type="button" class="ibtn" data-act="free" data-server="${esc(s.id)}" title="${L('تغییر سقف رایگان', 'Change the free amount')}" aria-label="${L('تغییر سقف رایگان', 'Change the free amount')}" aria-haspopup="dialog">${icon('edit')}</button>`;
  const more = !m.all ? L('سقفی تعیین نکردی', 'No limit is set') : m.part >= 1 ? L('بخش رایگان تموم شده و بقیه پولی حساب می‌شه', 'The free part is used up, the rest is charged')
    : `${n(m.left)}${L(' روز تا شروع ماه بعد', m.left === 1 ? ' day until it starts again' : ' days until it starts again')}${m.ahead === null ? '' : L('، با این مصرف تا اون موقع حدود ', ', about ') + size(m.ahead) + L('', ' by then at this pace')}`;
  return `<div class="quota"><div class="row"><div class="stack"><span class="small">${L('دریافت این ماه', 'Received this month')}</span><div class="left"><strong class="big num">${size(m.in)}</strong>${m.all ? `<span class="small num">${L('از ', 'of ')}${size(m.all)}${L(' رایگان', ' free')}</span>` : ''}</div></div>${edit}</div>
    ${m.all ? `<progress class="${m.part >= 0.8 ? 'low' : ''}" value="${Math.min(m.in, m.all)}" max="${m.all}" aria-label="${L('مصرف ترافیک رایگان', 'Free traffic used')}"></progress>` : ''}<p class="small">${more}.${m.late ? L(' شمارش از ', ' Counted since ') + DAY().format(new Date(m.from)) + L(' شروع شده.', '.') : ''}</p></div>`;
}
const quotaWarning = () => data.servers.filter(known).map(s => [s, month(s)]).filter(([, m]) => m && m.all && (m.part >= 0.8 || (m.ahead && m.ahead > m.all))).map(([s, m]) => `<p class="callout callout--warn">${m.part >= 1
  ? L('ترافیک رایگان این ماهِ ', 'The free traffic of this month is used up on ') + title(s) + L(' تموم شده. کیف پول آروان رو شارژ نگه دار، یا از بخش تانل راه «مستقیم» رو بزن.', '. Keep the wallet of your cloud account charged, or switch to Direct under Tunnel.')
  : L('ترافیک رایگان این ماهِ ', 'The free traffic of this month on ') + title(s) + L(' داره تموم می‌شه: ', ' is running out: ') + n(m.part * 100) + L('٪ مصرف شده.', '% is used.')}</p>`).join('');
function serverCard(s) {
  const head = `<div class="head"><h2>${title(s)}</h2>${waiting(s) ? `<span class="small">${L('در حال اتصال', 'Connecting')}</span>` : s.online ? `<span class="small">${ltr(s.host)}</span>` : `<span class="bad">${L('در دسترس نیست', 'Unreachable')}</span>`}</div>`;
  if (waiting(s)) return `<section class="card" aria-busy="true">${head}<div class="gauges">${gauge(L('پردازنده', 'CPU'), null)}${gauge(L('رم', 'RAM'), null)}${gauge(L('دیسک', 'Disk'), null)}</div>${sk('wide')}${sk('wide')}</section>`;
  if (!known(s) || !s.online) return `<section class="card">${head}${away(s)}</section>`;
  const m = s.machine, cold = m.ready === false, count = Object.values(s.usage).filter(u => u.online).length;
  return `<section class="card">${head}<div class="gauges" data-live="load-${esc(s.id)}">${gauge(L('پردازنده', 'CPU'), cold ? null : m.cpu || 0, L('روشن از ', 'up ') + span(m.uptime || 60))}${gauge(L('رم', 'RAM'), m.ram || 0, size(m.ram_total || 0))}${gauge(L('دیسک', 'Disk'), m.disk || 0, size(m.disk_total || 0))}</div>
    <dl class="facts" data-live="net-${esc(s.id)}"><div><dt>${L('دریافت در ثانیه', 'Download')}</dt><dd class="num">${cold ? sk() : size(m.rx || 0) + L('', '/s')}</dd></div><div><dt>${L('ارسال در ثانیه', 'Upload')}</dt><dd class="num">${cold ? sk() : size(m.tx || 0) + L('', '/s')}</dd></div><div><dt>${L('وصل به این سرور', 'Connected here')}</dt><dd class="num">${n(count)}${L(' نفر', '')}</dd></div>${s.traffic ? `<div><dt>${L('دریافت ۳۰ روز', 'Received, 30 days')}</dt><dd class="num">${size(s.traffic.in)}</dd></div><div><dt>${L('ارسال ۳۰ روز', 'Sent, 30 days')}</dt><dd class="num">${size(s.traffic.out)}</dd></div>` : ''}</dl>${quota(s)}</section>`;
}
function siteTest() {
  const s = iran() && known(iran()) && iran().online && iran().test.at ? iran() : data.servers.find(x => x.id === data.me), t = s.test;
  const head = `<div class="head"><div class="stack"><h2>${L('سایت‌های فیلتر باز می‌شن؟', 'Does it get past filtering?')}</h2>${t.at ? `<p class="small">${s.role === 'iran' ? L('تست از داخل سرور ایران، ', 'From inside the Iran server, ') : L('از سرور خارج، ', 'From the foreign server, ')}${ago(t.at)}</p>` : ''}</div>${testButton()}</div>`;
  if (!t.at) return `<section class="card" aria-busy="true">${head}${sk('wide')}${sk('wide')}<p class="note">${L('اولین تست یکی دو دقیقه بعد از روشن شدن پنل انجام می‌شه.', 'The first test runs a minute or two after the panel starts.')}</p></section>`;
  return `<section class="card">${head}<table><thead><tr><th scope="col">${L('سایت', 'Site')}</th><th scope="col">${L('بدون وی‌پی‌ان', 'Without VPN')}</th><th scope="col">${L('با وی‌پی‌ان', 'With VPN')}</th></tr></thead><tbody>${t.sites.map(x => `<tr><th scope="row">${SITE[x.key]()}</th><td>${testing ? sk() : mark(x.direct, x.direct ? L('باز', 'Open') : L('بسته', 'Blocked'))}</td><td>${testing ? sk() : mark(x.vpn, x.vpn ? L('باز', 'Open') : L('بسته', 'Blocked'))}</td></tr>`).join('')}</tbody></table></section>`;
}

// ---------------------------------------------------------------- screens
const TITLES = { overview: () => L('وضعیت', 'Status'), users: () => L('کاربران', 'Users'), tunnel: () => L('تانل', 'Tunnel'), protocols: () => L('پروتکل‌ها', 'Protocols'), settings: () => L('تنظیمات', 'Settings') };
const avatar = (p, on) => `<span class="avatar${on ? ' avatar--on' : ''}" aria-hidden="true">${icon('user')}</span>`;
const devices = x => n(x) + L(' دستگاه', x === 1 ? ' device' : ' devices');
// The limits of one person, for the popup and for the details of a user.
const limitFields = (id, p) => {
  const left = !p ? '' : p.wait || (p.expires ? Math.max(0, Math.ceil((p.expires - Date.now() / 1000) / 86400)) : '');
  const field = (key, label, value, mode, quick) => `<div class="field field--short"><label for="${key}${id}">${label}</label><input id="${key}${id}" name="${key}" dir="ltr" inputmode="${mode}" autocomplete="off" placeholder="${L('نامحدود', 'Unlimited')}" value="${value}">${p ? '' : `<div class="quick">${quick.map(x => `<button type="button" data-fill="${key}${id}" data-value="${x}">${x ? n(x) : '∞'}</button>`).join('')}</div>`}</div>`;
  const check = (key, on, label) => `<label><input type="checkbox" name="${key}" value="1"${on ? ' checked' : ''}>${label}</label>`;
  return `<div class="limits">${field('gb', L('حجم (گیگ)', 'Data (GB)'), p && p.quota ? +(p.quota / 2 ** 30).toFixed(3) : '', 'decimal', [10, 30, 50, 0])}${field('days', L('مدت (روز)', 'Days'), left, 'numeric', [7, 30, 90, 0])}${field('devices', L('تعداد دستگاه', 'Devices'), p ? p.limit || '' : 2, 'numeric', [1, 2, 3, 0])}</div>
    <div class="checks">${check('wait', p && p.wait, L('روزها از اولین اتصال حساب بشه', 'Count the days from the first connection'))}${check('monthly', p && p.monthly, L('حجم هر ۳۰ روز از نو شروع بشه', 'Renew the data every 30 days'))}</div>`;
};
// New user: a popup of its own, so the refresh of the page behind it never touches what is typed.
const popup = $('#popup'), question = $('#ask'), code = $('#code');
const closer = () => `<button type="button" class="ibtn" data-close aria-label="${L('بستن', 'Close')}" title="${L('بستن', 'Close')}">${icon('close')}</button>`;
// A question or a QR code, above everything else. The row behind it stays as it is.
let answer = null;
function ask(title, body, button, run, plain) {
  answer = run;
  question.innerHTML = `<div class="popup-in"><div class="head"><h2 id="ask-title">${title}</h2>${closer()}</div>${body}${button ? `<div class="actions"><button type="button" class="btn ${plain ? 'btn--primary' : 'btn--danger'}" data-yes>${plain ? '' : icon('trash')}${button}</button><button type="button" class="btn btn--quiet" data-close>${L('انصراف', 'Cancel')}</button></div>` : ''}</div>`;
  question.className = 'popup popup--small';
  question.showModal();
}
question.addEventListener('click', e => {
  if (e.target.closest('[data-yes]')) { question.close(); answer(); } else if (e.target === question || e.target.closest('[data-close]')) question.close();
});
// One QR code in a popup of its own, over whatever is open.
function showCode(label, src, text) {
  code.innerHTML = `<div class="popup-in"><div class="head"><h2 id="code-title"><bdi>${esc(label)}</bdi></h2>${closer()}</div><img class="qr" alt="${L('کد QR', 'QR code')}" src="${esc(src)}">
    <p class="note">${L('با برنامهٔ وی‌پی‌ان روی گوشی اسکنش کن.', 'Scan it with the VPN app on a phone.')}</p>${text ? `<button type="button" class="btn btn--primary" data-act="copy" data-text="${esc(text)}">${icon('copy')}${L('کپی لینک', 'Copy link')}</button>` : ''}</div>`;
  code.showModal();
}
code.addEventListener('click', e => { if (e.target === code || e.target.closest('[data-close]')) code.close(); });
document.addEventListener('load', e => { if (e.target.matches('img.qr')) e.target.dataset.ready = ''; }, true);
const person = id => data.people.find(p => p.id === id);
// Every link of one person, each with its own copy and QR button.
function askLinks(p) {
  const at = iran() && known(iran()) ? iran() : data.servers.find(s => s.id === data.me), trusted = [at, ...data.servers].find(s => known(s) && s.online && s.domain && (s.trusted ?? s.cert));
  const page = (trusted || at).pages + p.token, sub = trusted ? page + '/sub' : '';
  const line = (i, name, more, text, qr) => `<li class="line"><span class="chip">${icon(i)}</span><div class="stack"><strong><bdi>${name}</bdi></strong><span class="small">${more}</span></div>
    <div class="actions">${qr ? `<button type="button" class="btn btn--quiet" data-act="qr" data-src="api/qr/${p.id}/${qr}.svg" data-label="${esc(name)}" data-text="${esc(text)}" aria-haspopup="dialog">${icon('qr')}<span>${L('کد QR', 'QR code')}</span></button>` : ''}<button type="button" class="btn" data-act="copy" data-text="${esc(text)}">${icon('copy')}${L('کپی', 'Copy')}</button></div></li>`;
  const every = p.groups.flatMap(g => g.links).filter(l => l.key !== 'wireguard').map(l => l.text).join('\n');
  ask(L('لینک‌های ', 'Links of ') + `<bdi>${esc(p.name)}</bdi>`, `<ul class="lines">
    ${line('users', L('صفحهٔ کاربر', 'User page'), L('همین رو براش بفرست؛ همه‌چیز توشه', 'Send this one, it has everything'), page)}
    ${p.message && p.message.fa ? `<li class="line"><span class="chip">${icon('send')}</span><div class="stack"><strong>${L('پیام آماده', 'Ready message')}</strong><span class="small">${L('لینک‌ها، حجم، روز و پشتیبانی', 'Links, data, days and support')}</span></div>
    <div class="actions">${[['fa', 'فارسی'], ['en', 'English']].map(([k, t]) => `<button type="button" class="btn" data-act="copy" data-text="${esc(p.message[k])}" aria-label="${L('کپی پیام ', 'Copy message, ')}${t}">${icon('copy')}<bdi lang="${k}">${t}</bdi></button>`).join('')}</div></li>` : ''}
    ${p.license ? line('key', L('شناسهٔ اشتراک', 'Subscription ID'), L('برای برنامهٔ Alirewa VPN', 'For the Alirewa VPN app'), p.license) : ''}
    ${sub ? line('link', L('لینک اشتراک', 'Subscription link'), L('همهٔ سرورها یکجا توی برنامه', 'Every server at once in the app'), sub, 'sub/sub') : ''}
    ${sub ? data.servers.filter(s => s !== trusted && known(s) && s.domain && (s.trusted ?? s.cert)).map(s => line('link', L('لینک اشتراک زاپاس', 'Spare subscription link'), L('اگه بالایی باز نشد، روی ', 'If the first does not open, on ') + title(s), s.pages + p.token + '/sub')).join('') : ''}</ul>
    ${p.groups.map((g, i) => `<section class="stack stack--wide"><div class="head"><h3>${g.from === 'iran' ? L('از طریق ایران', 'Through Iran') : L('مستقیم به ', 'Direct to ') + titleOf(g.from)}</h3>${i || !every ? '' : `<button type="button" class="btn btn--quiet" data-act="copy" data-text="${esc(every)}">${icon('copy')}${L('کپی همهٔ کانفیگ‌ها', 'Copy all configs')}</button>`}</div>
      <ul class="lines">${g.links.map(l => line(l.key, NAME[l.key], ltr(data.ports[l.key].net.toUpperCase() + ' ' + data.ports[l.key].port), l.text, `${g.from}/${l.key}`)).join('')}</ul></section>`).join('')}`);
  question.className = 'popup';
}
// What a person opens. A server sees addresses, so the app is a guess from a list of well-known ones.
const APP_OF = [['Instagram', /(^|\.)(instagram\.com|cdninstagram\.com|ig\.me)$/], ['YouTube', /(^|\.)(youtube\.com|googlevideo\.com|ytimg\.com|youtu\.be|youtubei\.googleapis\.com|ggpht\.com)$/],
  ['Telegram', /(^|\.)(telegram\.org|t\.me|telegram\.me|telegra\.ph|telesco\.pe)$|^149\.154\.1[67]\d\.|^91\.108\.|^95\.161\.(6[4-9]|7\d)\.|^2001:(67c:4e8|b28:f23)/], ['WhatsApp', /(^|\.)whatsapp\.(com|net)$/], ['Facebook', /(^|\.)(facebook\.com|fbcdn\.net|facebook\.net|messenger\.com)$/],
  ['X', /(^|\.)(x\.com|twitter\.com|twimg\.com|t\.co)$/], ['TikTok', /(^|\.)(tiktok(cdn|v)?(-\w+)?\.com|byteoversea\.com|ibytedtos\.com)$/], ['Spotify', /(^|\.)(spotify\.com|scdn\.co|spotifycdn\.com)$/], ['Netflix', /(^|\.)(netflix\.com|nflxvideo\.net|nflximg\.net|nflxso\.net)$/],
  ['ChatGPT', /(^|\.)(openai\.com|chatgpt\.com|oaistatic\.com|oaiusercontent\.com)$/], ['GitHub', /(^|\.)(github\.com|githubusercontent\.com|githubassets\.com|ghcr\.io)$/], ['Discord', /(^|\.)discord(app)?\.(com|net|gg|media)$/],
  ['Steam', /(^|\.)(steampowered\.com|steamcommunity\.com|steamstatic\.com|steamcontent\.com|steamserver\.net)$/], ['LinkedIn', /(^|\.)(linkedin\.com|licdn\.com)$/], ['Reddit', /(^|\.)(reddit\.com|redd\.it|redditmedia\.com|redditstatic\.com)$/], ['Microsoft', /(^|\.)(microsoft\.com|windows\.com|windowsupdate\.com|office\.(com|net)|office365\.com|live\.com|msn\.com|bing\.com|skype\.com|azureedge\.net|msftconnecttest\.com|visualstudio\.com)$/],
  ['Apple', /(^|\.)(apple\.com|icloud\.com|mzstatic\.com|apple-dns\.net|aaplimg\.com|icloud-content\.com)$/], ['Google', /(^|\.)(google(\.com?)?\.\w+|googleapis\.com|gstatic\.com|googleusercontent\.com|gvt\d\.com|android\.com|google-analytics\.com|googletagmanager\.com|doubleclick\.net|googlesyndication\.com|app-measurement\.com)$/]];
const appOf = host => (APP_OF.find(([, rx]) => rx.test(host)) || [''])[0];
let seen = null; // the open activity popup: { id, tab, sites, last, missing }
async function askActivity(id) {
  seen = { id, tab: seen && seen.id === id ? seen.tab : 'sites' };
  drawActivity();
  const mine = seen, on = data.servers.filter(s => known(s) && s.online);
  const got = await Promise.allSettled(on.map(s => call('activity', { server: s.id, id }))), good = got.filter(x => x.status === 'fulfilled').map(x => x.value);
  if (seen !== mine) return; // closed, or asked again
  const sites = {};
  good.flatMap(x => x.sites).forEach(([host, count, at]) => { const was = sites[host] || [0, 0]; sites[host] = [was[0] + count, Math.max(was[1], at)]; });
  Object.assign(seen, { sites: Object.entries(sites).sort((a, b) => b[1][0] - a[1][0]), last: good.flatMap(x => x.last).sort((a, b) => b[0] - a[0]).slice(0, 100), missing: data.servers.length - good.length });
  drawActivity();
}
function drawActivity() {
  const p = person(seen.id);
  if (!p) return question.close();
  const { sites, last, tab } = seen, TIME = new Intl.DateTimeFormat(L('fa-IR-u-ca-persian', 'en-GB'), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
  const total = sites ? sites.reduce((a, [, x]) => a + x[0], 0) : 0, apps = {};
  (sites || []).forEach(([host, x]) => { const a = appOf(host); if (a) apps[a] = (apps[a] || 0) + x[0]; });
  const top = Object.entries(apps).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const line = (host, a, b) => `<li class="visit"><span class="visit-site"><bdi dir="ltr">${esc(host)}</bdi>${appOf(host) ? `<span class="small"><bdi>${appOf(host)}</bdi></span>` : ''}</span><span class="small num">${a}</span><span class="small num">${b}</span></li>`;
  const body = !sites ? `<div class="stack stack--wide" aria-busy="true">${sk('wide').repeat(5)}</div>`
    : !sites.length ? `<p class="note">${p.log ? L('هنوز چیزی ثبت نشده. چند ثانیه بعد از باز کردن یه سایت، اینجا دیده می‌شه.', 'Nothing yet. A site shows up here a few seconds after it is opened.') : L('ثبت فعالیت این کاربر خاموشه.', 'Activity of this user is not recorded.')}</p>`
    : `${top.length ? `<section class="stack stack--wide"><h3>${L('بیشترین برنامه‌ها', 'Most used apps')}</h3><ul class="bars">${top.map(([a, c]) => `<li><bdi>${a}</bdi><progress value="${c}" max="${top[0][1]}" aria-hidden="true"></progress><span class="small num">${n(Math.max(1, c / total * 100))}${L('٪', '%')}</span></li>`).join('')}</ul></section>` : ''}
      <div class="tabs" role="group">${[['sites', L('پربازدیدترین‌ها', 'Most opened')], ['last', L('آخرین‌ها', 'Latest')]].map(([k, t]) => `<button type="button" data-act="activity-tab" data-tab="${k}" aria-pressed="${k === tab}">${t}</button>`).join('')}</div>
      <ul class="visits">${tab === 'sites' ? sites.slice(0, 100).map(([host, x]) => line(host, n(x[0]) + L(' بار', x[0] === 1 ? ' time' : ' times'), ago(x[1]))).join('') : last.map(x => line(x[1], `<bdi dir="ltr">${esc(x[3])}</bdi>`, TIME.format(new Date(x[0] * 1000)))).join('')}</ul>`;
  const at = question.open ? question.scrollTop : 0;
  question.innerHTML = `<div class="popup-in"><div class="head"><div class="who">${avatar(p, sum(p.id).online)}<h2 id="ask-title">${L('فعالیت ', 'Activity of ')}<bdi>${esc(p.name)}</bdi></h2></div><div class="actions"><button type="button" class="ibtn" data-act="activity" data-id="${p.id}" title="${L('تازه کردن', 'Refresh')}" aria-label="${L('تازه کردن', 'Refresh')}">${sites ? icon('refresh') : spin}</button>${closer()}</div></div>
    <div class="row"><div class="stack"><strong>${L('ثبت سایت‌ها و آدرس‌ها', 'Record sites and addresses')}</strong><p class="small">${L('یک هفته روی سرورهای خودت می‌مونه. صفحهٔ کاربر این رو نشون نمی‌ده؛ بهتره خودت بهش بگی. با عوض کردنش، ممکنه اتصال همه یه لحظه قطع و وصل بشه.', 'Kept for a week on your own servers. The user page does not show this, so tell them yourself. Changing it can reconnect everyone for a moment.')}</p></div><button class="switch" role="switch" aria-checked="${p.log}" aria-label="${L('ثبت سایت‌ها و آدرس‌ها', 'Record sites and addresses')}" data-act="activity-log" data-id="${p.id}"></button></div>
    ${body}${seen.missing ? `<p class="small">${L('یکی از سرورها جواب نداد و فعالیتش اینجا نیست.', 'One server did not answer, so its part is missing.')}</p>` : ''}
    <p class="small">${L('سرور فقط آدرس‌ها رو می‌بینه، نه محتوا رو. اسم برنامه‌ها از روی آدرس حدس زده می‌شه.', 'A server sees addresses, not contents. App names are guessed from the address.')}</p>
    ${sites && sites.length ? `<div class="actions"><button type="button" class="btn btn--quiet" data-act="activity-clear" data-id="${p.id}">${icon('trash')}${L('پاک کردن سابقه', 'Clear history')}</button></div>` : ''}</div>`;
  question.className = 'popup';
  if (!question.open) question.showModal();
  question.scrollTop = at;
}
question.addEventListener('close', () => { seen = null; });
const ASK = {
  delete: d => [L('حذف ', 'Delete ') + `<bdi>${esc(person(d.id).name)}</bdi>${L('؟', '?')}`, L('اتصالش قطع می‌شه و لینکش دیگه کار نمی‌کنه. برنمی‌گرده.', 'They are disconnected and their link stops working. This cannot be undone.'), L('حذف کن', 'Delete'), () => act('people/delete', { id: d.id })],
  reset: d => [L('مصرف ', 'Reset the usage of ') + `<bdi>${esc(person(d.id).name)}</bdi>${L(' صفر بشه؟', '?')}`, L('حجمش از نو حساب می‌شه. روزهاش عوض نمی‌شه.', 'Their data starts from zero. The days stay as they are.'), L('صفر کن', 'Reset'), () => act('people/edit', { id: d.id, reset: 1 })],
  'site-delete': d => [L('حذف ', 'Delete ') + `<bdi>${esc(d.domain)}</bdi>${L('؟', '?')}`, d.kind === 'files' || d.kind === 'showcase' ? L('سایت و همهٔ فایل‌هاش از سرور پاک می‌شن.', 'The site and all its files are removed from the server.') : L('این دامنه دیگه سایتی رو نشون نمی‌ده.', 'This domain will not show a site any more.'), L('حذف کن', 'Delete'), () => act('sites/delete', { server: d.server, domain: d.domain })],
  'server-remove': d => [L('برداشتن ', 'Remove ') + titleOf(d.name) + L('؟', '?'), L('سرور ایران دیگه از این سرور استفاده نمی‌کنه. برای برگردوندنش توکنش لازمه.', 'The Iran server stops using it. You need its token to add it again.'), L('بردار', 'Remove'), () => act('tunnel/remove', { server: 'iran', name: d.name })],
  route: d => [ROUTE[d.mode].ask(), ROUTE[d.mode].warn() + (routeTest(d.mode).good ? '' : ` <strong class="bad">${L('توی آخرین تست هیچ پروتکلی از این راه وصل نشد.', 'In the last test nothing got through this way.')}</strong>`), L('عوض کن', 'Switch'), () => act('route', { mode: d.mode }, null, L('راه اتصال عوض شد', 'Route changed')), true],
  'bot-remove': d => [L('ربات حذف بشه؟', 'Remove the bot?'), L('توکن و فهرست کسایی که به ربات وصل شدن پاک می‌شه. خود ربات توی BotFather می‌مونه.', 'The token and the list of connected people are deleted. The bot itself stays in BotFather.'), L('حذف کن', 'Remove'), () => act('bot/remove', { server: d.server })],
  forget: () => [L('حذف سرور ایران؟', 'Remove the Iran server?'), L('فقط از این پنل برداشته می‌شه و چیزی روی خود سرور پاک نمی‌شه.', 'It only leaves this panel. Nothing is deleted on that server.'), L('حذف کن', 'Remove'), () => act('tunnel/forget', {})],
};
function showDetails() {
  if (!shown) return;
  if (!details) return popup.close();
  if (popup.dataset.html !== details) {
    popup.dataset.html = details;
    const at = popup.scrollTop;
    popup.innerHTML = details;
    decorate(popup);
    popup.scrollTop = at;
  }
}
const sameName = x => x.normalize('NFKC').replace(/ي/g, 'ی').replace(/ك/g, 'ک').toLowerCase().trim().replace(/\s+/g, ' ');
const taken = name => data.people.some(p => sameName(p.name) === sameName(name));
const configName = (text, user) => (text + (text.includes('{server}') ? '' : ' {server}') + (text.includes('{protocol}') ? '' : ' {protocol}')).replace(/\{(user|server|protocol)\}/g, (_, k) => ({ user, server: data.servers.length > 1 ? (iran() ? 'Iran' : foreign()[0].place ? foreign()[0].place[1] : 'Direct') : '', protocol: 'Reality' })[k]).replace(/\s+/g, ' ').trim();
function newUser() {
  popup.innerHTML = `<form class="popup-in" data-form="people/add"><div class="head"><h2 id="popup-title">${L('کاربر جدید', 'New user')}</h2>${closer()}</div>
    <div class="field"><label for="name">${L('اسم', 'Name')}</label><input id="name" name="name" maxlength="40" autocomplete="off" required aria-describedby="name-note"><p class="small" id="name-note" aria-live="polite"></p></div>
    <fieldset><legend class="hide">${L('محدودیت‌ها', 'Limits')}</legend>${limitFields('new')}</fieldset>
    <p class="error bad" role="alert" hidden></p><div class="actions"><button class="btn btn--primary">${icon('plus')}${L('ساختن کاربر', 'Create user')}</button><button type="button" class="btn btn--quiet" data-close>${L('انصراف', 'Cancel')}</button></div></form>`;
  popup.className = 'popup popup--form';
  nameNote();
  popup.showModal();
  $('#name').focus();
}
function nameNote() {
  const input = $('#name'), name = input.value.trim(), used = name && taken(name);
  input.setCustomValidity(used ? L('این اسم قبلاً ثبت شده', 'This name is taken') : '');
  $('#name-note').className = used ? 'small bad' : 'small';
  $('#name-note').innerHTML = used ? L('این اسم قبلاً ثبت شده. یه اسم دیگه بنویس.', 'This name is taken. Choose another one.') : `${L('اسم کانفیگ توی برنامه: ', 'Config name in the app: ')}<bdi dir="ltr">${esc(configName(data.label, name || L('اسم', 'name')))}</bdi>`;
}
popup.addEventListener('input', e => { if (e.target.id === 'name') nameNote(); else if (shown) dirty = true; });
popup.addEventListener('close', () => { shown = ''; delete popup.dataset.html; dirty = false; });
popup.addEventListener('click', e => {
  const fill = e.target.closest('[data-fill]');
  if (fill) $('#' + fill.dataset.fill).value = +fill.dataset.value || '';
  else if (e.target.closest('[data-close]') || (e.target === popup && shown)) popup.close();
});
// Everyone who is connected right now, on any server.
function onlineStrip() {
  const on = data.people.filter(p => sum(p.id).online), wait = !on.length && young(15), name = L('کاربرهای آنلاین', 'Online users');
  if (wait) return `<section class="online" data-live="online" aria-label="${name}" aria-busy="true"><h2>${L('کی وصله؟', 'Who is online?')}</h2>${sk('wide')}</section>`;
  return `<section class="online" data-live="online" aria-label="${name}"><h2>${on.length ? n(on.length) + L(' نفر الان وصله', ' online now') : L('الان کسی وصل نیست', 'Nobody is online now')}</h2>${on.length ? `<ul>${on.map((p, i) => `<li><a href="#users">${avatar(p, true)}<bdi>${esc(p.name)}</bdi><span class="small num">(${devices(Math.max(1, p.devices.filter(d => d.ok).length))})</span></a>${i < on.length - 1 ? L('،', ',') : ''}</li>`).join('')}</ul>` : ''}</section>`;
}
const SCREENS = {
  overview() {
    const [kind, text, more] = health(), closed = foreign().filter(known).flatMap(s => iran() && s.online ? s.closed : []);
    return `<section class="card"><div class="stack"><h1 class="${kind === 'bad' ? 'bad' : ''}">${text}</h1>${more ? `<p class="note">${more}</p>` : ''}</div>${routeLine()}</section>${moved()}${quotaWarning()}${onlineStrip()}
      ${closed.length ? `<p class="callout callout--warn">${L('این پورت‌های سرور ایران بسته‌ست. توی فایروال آروان بازشون کن:', 'These ports of the Iran server are closed from outside. Open them in the ArvanCloud firewall:')} ${ltr('TCP ' + closed.join(', '))}</p>` : ''}
      <div class="pair">${data.servers.map(serverCard).join('')}</div>${siteTest()}`;
  },
  users() {
    const at = iran() && known(iran()) ? iran() : data.servers.find(s => s.id === data.me);
    const trusted = [at, ...data.servers].find(s => known(s) && s.online && s.domain && (s.trusted ?? s.cert));
    const spare = data.servers.filter(s => s !== trusted && known(s) && s.domain && (s.trusted ?? s.cert)); // the same link on the other domains
    const tool = (i, label, attrs) => `<button type="button" class="ibtn" title="${label}" aria-label="${label}" ${attrs}>${icon(i)}</button>`;
    const DATE = new Intl.DateTimeFormat(L('fa-IR-u-ca-persian', 'en-GB'), { day: 'numeric', month: 'long' });
    const people = [...data.people].sort((a, b) => sum(b.id).online - sum(a.id).online); // online first
    const rows = people.map(p => {
      const u = sum(p.id), left = p.expires ? Math.max(0, Math.ceil((p.expires - Date.now() / 1000) / 86400)) : p.wait || null, used = p.devices.filter(d => d.ok).length, cut = p.devices.length - used;
      const rest = Math.max(0, p.quota - p.used), low = p.quota && rest <= p.quota / 10;
      const sub = trusted ? `${trusted.pages}${p.token}/sub` : '';
      const state = !p.on ? L('خاموش', 'Off') : !p.active ? `<span class="bad">${L('اعتبارش تموم شده', 'Plan ended')}</span>` : u.online ? `<span class="ok">${L('وصله', 'Online')}${used ? L('، ', ', ') + devices(used) : ''}</span>${cut ? `<span class="bad">${L('، ', ', ')}${n(cut)}${L(' دستگاه اضافه بسته شد', ' over the limit')}</span>` : ''}` : u.seen ? ago(u.seen) : L('هنوز وصل نشده', 'Never connected');
      const volume = p.quota ? `<div class="left"><strong>${size(rest)}</strong><span class="small">${L('مونده از ', 'left of ')}${size(p.quota)}</span></div><progress class="${low ? 'low' : ''}" value="${rest}" max="${p.quota}" aria-label="${L('حجم باقی‌مونده', 'Data left')}"></progress>`
        : `<div class="left"><strong>${L('نامحدود', 'Unlimited')}</strong></div><span class="small">${L('مصرف: ', 'Used: ')}${size(p.used)}</span>`;
      const time = left === null ? `<div class="left"><strong>${L('نامحدود', 'Unlimited')}</strong></div>` : `<div class="left"><strong class="${left <= 3 ? 'bad' : ''}">${n(left)}${L(' روز', left === 1 ? ' day' : ' days')}</strong></div><span class="small">${p.wait ? L('از اولین اتصال', 'from the first connection') : L('تا ', 'until ') + DATE.format(new Date(p.expires * 1000))}</span>`;
      const qr = (id, label, text) => tool('qr', L('کد QR', 'QR code'), `data-act="qr" data-src="api/qr/${id}.svg" data-label="${esc(label)}" data-text="${esc(text)}" aria-haspopup="dialog"`);
      const buttons = `<button class="btn" data-act="links" data-id="${p.id}" aria-haspopup="dialog"${p.on ? '' : ' disabled'}>${icon('link')}${L('لینک‌ها', 'Links')}</button>${tool('log', L('فعالیت ', 'Activity of ') + esc(p.name), `data-act="activity" data-id="${p.id}" aria-haspopup="dialog"`)}${tool('trash', L('حذف', 'Delete'), `data-act="ask" data-what="delete" data-id="${p.id}" aria-haspopup="dialog"`)}${tool('details', `${L('جزئیات', 'Details')} ${esc(p.name)}`, `data-act="details" data-id="${p.id}" aria-haspopup="dialog"`)}`;
      const row = `<tr class="user${p.on ? '' : ' off'}"><th scope="row"><div class="who" data-live="who-${p.id}">${avatar(p, u.online)}<div class="stack"><h3><bdi>${esc(p.name)}</bdi></h3><span class="small">${state}</span></div></div></th>
        <td class="num" data-live="data-${p.id}" data-label="${L('حجم', 'Data')}">${volume}</td><td class="num" data-label="${L('زمان', 'Time')}">${time}</td>
        <td class="user-on"><button class="switch" role="switch" aria-checked="${p.on}" aria-label="${L('فعال بودن ', 'Enable ')}${esc(p.name)}" data-act="toggle" data-id="${p.id}"></button></td><td class="user-do"><div class="actions">${buttons}</div></td></tr>`;
      if (shown !== p.id) return row;
      const io = data.servers.filter(known).reduce((a, s) => { const x = s.usage[p.id]; return x ? [a[0] + x.down, a[1] + x.up] : a; }, [0, 0]);
      const g = p.groups.find(x => x.from === picked[p.id]) || p.groups[0], name = x => x.from === 'iran' ? L('از طریق ایران', 'Through Iran') : L('مستقیم به ', 'Direct to ') + titleOf(x.from);
      details = `<div class="popup-in"><div class="head"><div class="who">${avatar(p, u.online)}<div class="stack"><h2 id="popup-title"><bdi>${esc(p.name)}</bdi></h2><span class="small">${state}</span></div></div>${closer()}</div><div class="detail-grid">
        <section class="stack stack--wide"><h4>${icon('data')}${L('حجم و زمان', 'Data and time')}</h4>
          <dl class="facts facts--plain"><div><dt>${L('کل مصرف', 'Used')}</dt><dd class="num">${size(p.used)}</dd></div><div><dt>${L('دانلود', 'Download')}</dt><dd class="num">${size(io[0])}</dd></div><div><dt>${L('آپلود', 'Upload')}</dt><dd class="num">${size(io[1])}</dd></div></dl>
          <form class="form" data-form="people/edit" data-id="${p.id}"><div class="field"><label for="name${p.id}">${L('اسم', 'Name')}</label><input id="name${p.id}" name="name" maxlength="40" autocomplete="off" value="${esc(p.name)}" required></div>${limitFields(p.id, p)}<button class="btn">${L('ذخیره', 'Save')}</button><button type="button" class="btn btn--quiet" data-act="ask" data-what="reset" data-id="${p.id}" aria-haspopup="dialog">${L('صفر کردن مصرف', 'Reset usage')}</button>${error}</form></section>
        <section class="stack stack--wide"><h4>${icon('link')}${L('لینک اشتراک', 'Subscription link')}</h4>
          ${sub ? `<p class="note">${L('همهٔ سرورها رو یکجا به برنامه اضافه می‌کنه و حجم و روز باقی‌مونده رو نشون می‌ده.', 'Adds every server to the app at once and shows the data and days left.')}</p><div class="linkbox"><code dir="ltr">${esc(sub)}</code>${tool('copy', L('کپی لینک اشتراک', 'Copy subscription link'), `data-act="copy" data-text="${esc(sub)}"`)}${qr(`${p.id}/sub/sub`, L('لینک اشتراک', 'Subscription link'), sub)}</div>${spare.map(s => `<p class="small">${L('زاپاس، اگه لینک بالا باز نشد (', 'Spare, if the link above does not open (')}${title(s)}${L('):', '):')}</p><div class="linkbox"><code dir="ltr">${esc(s.pages + p.token + '/sub')}</code>${tool('copy', L('کپی لینک زاپاس', 'Copy spare link'), `data-act="copy" data-text="${esc(s.pages + p.token + '/sub')}"`)}</div>`).join('')}` : `<p class="note">${L('برای لینک اشتراک باید دامنه داشته باشی. از بخش ', 'A subscription link needs a domain with SSL. Connect one in ')}<a href="#settings">${TITLES.settings()}</a>${L(' اضافه‌ش کن.', '.')}</p>`}</section>
        <section class="stack stack--wide detail-all"><div class="head"><h4>${icon('phone')}${L('دستگاه‌های وصل', 'Connected devices')}</h4><span class="small num">${n(used)}${p.limit ? L(' از ', ' of ') + n(p.limit) : ''}</span></div>
          ${p.devices.length ? `<ul class="devices">${p.devices.map(d => `<li>${ltr(d.ip)}<span class="small">${L('وصل به ', 'on ')}${titleOf(d.from)}</span><span class="small num">${L('از ', 'for ')}${span(Date.now() / 1000 - d.since)}${L(' پیش', '')}</span>${d.ok ? mark(true, L('وصله', 'Connected')) : mark(false, L('بسته شد، بیشتر از سقفه', 'Blocked, over the limit'))}</li>`).join('')}</ul>` : `<p class="note">${L('الان هیچ دستگاهی وصل نیست.', 'No device is connected now.')}</p>`}
          <p class="small">${L('هر آی‌پی یه دستگاه حساب می‌شه. پس چند گوشی روی یه وای‌فای، یکی دیده می‌شن.', 'Each IP counts as one device, so phones on the same Wi-Fi count as one.')}</p></section>
        <section class="stack stack--wide detail-all"><div class="head"><h4>${icon('protocols')}${L('کانفیگ‌ها', 'Configs')}</h4>${p.groups.length > 1 ? `<div class="tabs" role="group" aria-label="${L('مسیر', 'Route')}">${p.groups.map(x => `<button type="button" data-act="pick" data-id="${p.id}" data-from="${esc(x.from)}" aria-pressed="${x === g}">${name(x)}</button>`).join('')}</div>` : ''}</div>
          ${g.links.length ? `<ul class="tiles">${g.links.map(l => { const id = `${p.id}/${g.from}/${l.key}`; return `<li class="tile"><span class="chip">${icon(l.key)}</span><div class="stack"><strong><bdi>${NAME[l.key]}</bdi></strong><span class="small">${ltr(data.ports[l.key].net.toUpperCase() + ' ' + data.ports[l.key].port)}</span></div>${tool('copy', L('کپی ', 'Copy ') + NAME[l.key], `data-act="copy" data-text="${esc(l.text)}"`)}${qr(id, NAME[l.key], l.text)}</li>`; }).join('')}</ul>` : ''}</section></div></div>`;
      return row;
    }).join('');
    const count = data.people.filter(p => sum(p.id).online).length;
    return `<div class="head"><div class="stack"><h1>${TITLES.users()}</h1><p class="small num">${n(data.people.length)}${L(' کاربر، ', data.people.length === 1 ? ' user, ' : ' users, ')}${n(count)}${L(' نفر وصل', ' online')}</p></div><button class="btn btn--primary" data-act="new-user" aria-haspopup="dialog">${icon('plus')}${L('کاربر جدید', 'New user')}</button></div>
      ${rows ? `<section class="card card--table"><table class="users"><thead><tr><th scope="col">${L('کاربر', 'User')}</th><th scope="col">${L('حجم', 'Data')}</th><th scope="col">${L('زمان', 'Time')}</th><th scope="col">${L('فعال', 'Active')}</th><th scope="col"><span class="hide">${L('کارها', 'Actions')}</span></th></tr></thead><tbody>${rows}</tbody></table></section>` : `<section class="card"><p class="note">${L('هنوز کاربری نداری. با دکمهٔ «کاربر جدید» اولیش رو بساز.', 'No users yet. Create the first one with “New user”.')}</p></section>`}`;
  },
  tunnel() {
    const ir = iran(), me = data.servers.find(s => s.id === data.me);
    if (me.single) return `<section class="card"><div class="stack"><h2>${L('این سرور تنها کار می‌کنه', 'This server works alone')}</h2><p class="note">${L('تانل خاموشه و کاربرها مستقیم وصل می‌شن. اگه سرور ایران گرفتی، تانل رو روشن کن تا توکن نصبش رو بگیری.', 'The tunnel is off and users connect directly. When you get an Iran server, turn the tunnel on to get its install token.')}</p></div><div class="actions"><button class="btn" data-act="open-tunnel">${L('روشن کردن تانل', 'Turn the tunnel on')}</button></div></section>`;
    const tokenCard = me.role === 'foreign' ? `<section class="card"><div class="stack"><h2>${ir ? L('توکن سرور خارج', 'Foreign server token') : L('اضافه کردن سرور ایران', 'Connect an Iran server')}</h2><p class="note">${L('موقع نصب روی سرور ایران همین توکن رو وارد کن، بقیه‌ش خودکاره. توکن مثل رمزه، به کسی نده.', 'Paste this token when installing on the Iran server. The rest is automatic. The token is a secret, share it with nobody.')}</p></div>
      ${token ? `<code class="code">${esc(token)}</code><div class="actions"><button class="btn btn--primary" data-act="copy" data-text="${esc(token)}">${L('کپی توکن', 'Copy token')}</button></div>` : `<div class="actions"><button class="btn${ir ? '' : ' btn--primary'}" data-act="token">${L('نمایش توکن', 'Show token')}</button></div>`}</section>` : '';
    if (!ir) return tokenCard;
    if (!known(ir) || !ir.online) return `${data.servers.length > 1 ? routeCard() : ''}<section class="card"><h2>${L('سرور ایران', 'Iran server')}</h2>${away(ir)}<p class="note">${L('پنلش رو با آی‌پی خودش باز کن. اگه دیگه سرور ایران نداری، از اینجا حذفش کن.', 'Open its own panel by its IP. If you no longer use the Iran server, remove it here.')}</p>
      <div class="actions">${me.role === 'foreign' ? `<button class="btn" data-act="ask" data-what="forget" aria-haspopup="dialog">${L('حذف سرور ایران', 'Remove the Iran server')}</button>` : ''}</div></section>${tokenCard}`;
    const t = ir.tunnel, off = t.exit === 'direct', used = best(t), many = t.servers.length > 1;
    const row = (tag, a, b, c, on) => `<button type="button" class="path" data-act="use" data-path="${esc(tag)}" aria-pressed="${on}"><span class="stack"><strong>${a}</strong><span class="small">${b}</span></span><span>${c}</span></button>`;
    return `${t.servers.length ? routeCard() : ''}<section class="card"><div class="stack"><h2>${L('سرور ایران از کجا به اینترنت وصل بشه؟', 'How the Iran server reaches the internet')}</h2><p class="note">${off ? L('الان با اینترنت ایران کار می‌کنه و سایت‌های فیلتر باز نمی‌شن.', 'It now uses Iranian internet, so filtering stays.') : L('الان از سرور خارج رد می‌شه. سایت‌های ایرانی مستقیم باز می‌شن.', 'Traffic leaves through the foreign server. Iranian sites open directly.')}</p></div>
        <div class="seg" role="group"><button type="button" data-act="exit" data-exit="tunnel" aria-pressed="${!off}">${L('تانل', 'Tunnel')}</button><button type="button" data-act="exit" data-exit="direct" aria-pressed="${off}">${L('اینترنت ایران', 'Iranian internet')}</button></div></section>
      ${t.servers.length && !off ? `<section class="card"><div class="head"><div class="stack"><h2>${L('مسیرهای تانل', 'Tunnel paths')}</h2><p class="note">${t.mode === 'auto' ? L('سریع‌ترین مسیری که کار می‌کنه خودکار انتخاب می‌شه.', 'The fastest healthy path is chosen automatically.') : L('روی یه مسیر ثابته. اگه قطع بشه خودش عوض نمی‌شه.', 'Locked to one path. It will not change if that path fails.')}</p></div>${testButton()}</div>
        <div class="paths">${row('auto', L('خودکار', 'Automatic'), used && t.mode === 'auto' ? L('الان روی ', 'Now on ') + method(used.method) : L('پیشنهادی', 'Recommended'), '', t.mode === 'auto')}${t.paths.map(p => row(p.tag, method(p.method) + (many ? ' ' + titleOf(p.server) : ''), (PATH[p.method.replace('6', '')] || (() => ''))(), p.ms === null ? `<span class="bad">${L('قطع', 'Down')}</span>` : ms(p.ms), t.mode === p.tag)).join('')}</div></section>` : ''}
      <section class="card"><div class="stack"><h2>${L('سرورهای خارج', 'Foreign servers')}</h2><p class="note">${L('اگه آی‌پی یکی فیلتر شد، یه سرور دیگه با توکنش اضافه کن. اتصال خودکار می‌ره روی اون.', 'If one IP gets blocked, add a second server by its token and traffic moves to it.')}</p></div>
        ${t.servers.length ? `<ul class="rows">${t.servers.map(s => `<li><div class="row row--wrap"><div class="stack"><h3>${titleOf(s.name)}</h3><p class="small">${ltr(s.ip)}</p></div><div class="actions"><button class="btn btn--quiet" data-act="ask" data-what="server-remove" data-name="${esc(s.name)}" aria-haspopup="dialog">${L('برداشتن', 'Remove')}</button></div></div></li>`).join('')}</ul>` : ''}
        <form class="form" data-form="tunnel/add" data-server="iran"><div class="field"><label for="token">${L('توکن سرور خارج', 'Foreign server token')}</label><input id="token" name="token" dir="ltr" required placeholder="AT1..." autocomplete="off"></div><button class="btn btn--primary">${L('اضافه کردن', 'Add')}</button>${error}</form></section>${tokenCard}`;
  },
  protocols() {
    const on = data.servers.filter(s => known(s) && s.online);
    const result = (s, k) => {
      const r = s.test.protocols.find(x => x.key === k && x.from === s.id);
      return !s.protocols[k].ready ? '' : testing ? sk() : !r ? `<span class="small">${L('هنوز تست نشده', 'Not tested')}</span>` : r.ms === null ? mark(false, L('وصل نشد', 'Failed')) : mark(true, ms(r.ms));
    };
    const cf = foreign().find(s => known(s) && s.online && s.cdn), ir = iran() && known(iran()) && iran().online ? iran() : null;
    return `<section class="card"><div class="head"><p class="note">${L('بهتره همه روشن باشن تا اگه یکی فیلتر شد، بقیه کار کنن. توی تست، سرور مثل یه گوشی با هر پروتکل وصل می‌شه.', 'Keep them all on, so there is another way if one gets blocked. The test connects with each protocol like a phone would.')}</p>${testButton()}</div>
      <table class="matrix"><thead><tr><th scope="col">${L('پروتکل', 'Protocol')}</th><th scope="col">${L('پورت', 'Port')}</th>${on.map(s => `<th scope="col">${title(s)}</th>`).join('')}</tr></thead><tbody>${Object.entries(data.ports).map(([k, p]) => `<tr><th scope="row"><div class="who"><span class="chip">${icon(k)}</span><div class="stack"><bdi>${NAME[k]}</bdi><span class="small">${ABOUT[k]()}</span></div></div></th><td data-label="${L('پورت', 'Port')}">${ltr(p.net.toUpperCase() + ' ' + p.port)}</td>${on.map(s => !s.protocols[k] ? `<td class="small">${L('اول سرور رو آپدیت کن', 'Update this server')}</td>` : `<td data-label="${s.role === 'iran' ? L('ایران', 'Iran') : L('خارج', 'Foreign')}"><div class="cell"><button class="switch" role="switch" aria-checked="${s.protocols[k].on && (!WEB.includes(k) || s.protocols[k].ready)}" aria-label="${NAME[k]}" data-act="protocol" data-server="${esc(s.id)}" data-key="${k}"${WEB.includes(k) && !s.domain ? ' disabled' : ''}></button>${WEB.includes(k) && !s.domain ? `<a href="#settings">${L('دامنه می‌خواد', 'Needs a domain')}</a>` : result(s, k)}</div></td>`).join('')}</tr>`).join('')}</tbody></table></section>
      ${guardCard()}
      <section class="card"><div class="stack"><h2>${L('سایت پوششی Reality', 'Reality disguise site')}</h2><p class="note">${L('Reality خودش رو جای این سایت جا می‌زنه. اگه از کار افتاد، یه سایت معروف دیگه که توی ایران بازه بنویس. لینک‌ها عوض می‌شن و لینک اشتراک خودش به‌روز می‌شه.', 'If Reality gets blocked, enter another well-known site that opens in Iran. It is checked before saving, and links change.')}</p></div>
        ${on.map(s => `<form class="form" data-form="sni" data-server="${esc(s.id)}"><div class="field"><label for="sni-${esc(s.id)}">${title(s)}</label><input id="sni-${esc(s.id)}" name="sni" dir="ltr" required value="${esc(s.sni)}"></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form>`).join('')}</section>
      ${cf ? `<section class="card"><div class="stack"><h2>${L('آی‌پی تمیز کلودفلر', 'Clean Cloudflare IP')}</h2><p class="note">${L('اگه کلودفلر کند شد، یه آی‌پی سریع‌تر پیدا کن. جستجو از داخل ایران انجام می‌شه و هر کاربر برای هر آی‌پی یه کانفیگ جدا می‌گیره، تا ۵ تا.', 'Everyone gets one config for each address here, up to five. The search runs inside Iran.')}</p></div>
        <form class="form" data-form="clean" data-server="${esc(cf.id)}"><div class="field"><label for="clean">${L('آی‌پی‌ها، با ویرگول', 'IPs, with commas')}</label><input id="clean" name="clean" dir="ltr" placeholder="104.16.0.1" value="${esc(cf.clean)}"></div><button class="btn btn--primary">${L('ذخیره', 'Save')}</button>${ir ? `<button type="button" class="btn" data-act="scan"${scanning ? ' disabled' : ''}>${scanning ? spin + L('در حال جستجو', 'Searching') : L('پیدا کردن آی‌پی سریع', 'Find the fastest')}</button>` : ''}${error}</form>
        ${ir && ir.scan.at ? (ir.scan.ips.length ? `<button class="btn btn--primary" data-act="clean" data-server="${esc(cf.id)}" data-ip="${esc(ir.scan.ips.map(x => x.ip).join(','))}">${L('استفاده از همه', 'Use all of them')}</button><ul class="configs">${ir.scan.ips.map(x => `<li class="config">${ltr(x.ip)}<div class="actions">${ms(x.ms)}<button class="btn" data-act="clean" data-server="${esc(cf.id)}" data-ip="${esc(x.ip)}">${L('استفاده', 'Use')}</button></div></li>`).join('')}</ul>` : `<p class="note">${L('هیچ آی‌پی‌ای جواب نداد. بعداً دوباره امتحان کن.', 'No address answered. Try again later.')}</p>`) : ''}</section>` : ''}`;
  },
  settings() {
    const ir = iran() && known(iran()) && iran().online ? iran() : null, me = data.servers.find(s => s.id === data.me);
    const card = s => {
      const head = `<div class="head"><h2>${title(s)}</h2>${s.id === data.me ? `<span class="small">${L('همین پنل', 'this panel')}</span>` : ''}</div>`;
      if (!known(s) || !s.online) return `<section class="card">${head}${away(s)}</section>`;
      return `<section class="card">${head}<div class="stack"><span class="small">${L('آدرس پنل', 'Panel address')}</span><div class="actions">${s.id === data.me ? ltr(new URL(s.panel).host) : `<a href="${esc(s.panel)}" target="_blank" rel="noreferrer">${ltr(new URL(s.panel).host)}</a>`}<button class="btn" data-act="copy" data-text="${esc(s.panel)}">${L('کپی لینک', 'Copy link')}</button></div></div>
        <form class="form" data-form="domain" data-server="${esc(s.id)}"><div class="field"><label for="d-${esc(s.id)}">${L('دامنه', 'Domain')}</label><input id="d-${esc(s.id)}" name="domain" dir="ltr" placeholder="vpn.example.com" value="${esc(s.domain)}"></div><button class="btn">${s.domain ? L('تغییر', 'Change') : L('وصل کردن', 'Connect')}</button>${error}</form>
        <p class="note">${!s.domain ? L('توی DNS دامنه‌ت یه رکورد A با آی‌پی ', 'In your DNS, create an A record with ') + ltr(s.host) + L(' بساز و دامنه رو اینجا بنویس. SSL خودکار فعال می‌شه.', ' and enter the domain here. SSL turns on by itself.') : s.cert ? `<span class="ok">${L('SSL فعاله', 'SSL is active')}</span>${s.cdn ? L('، پشت کلودفلر', ', behind Cloudflare') : ''}` : L('SSL هنوز فعال نشده. پورت ۸۰ رو باز بذار و چند دقیقه صبر کن.', 'SSL is not active yet. Keep port 80 open and wait a few minutes.')}</p>
        ${s.job === 'running' ? `<p class="callout" role="status">${L('در حال انجام. چند دقیقه طول می‌کشه.', 'Working. This can take a few minutes.')}</p>` : s.job === 'failed' ? `<p class="callout callout--warn">${L('آخرین کار کامل نشد. تنظیماتت سر جاشه. گزارش سرور رو ببین یا دوباره امتحان کن.', 'The last job did not finish. Your settings are kept. See the server log or try again.')}</p>` : ''}
        <div class="actions"><button class="btn" data-act="service" data-server="${esc(s.id)}" data-do="update"${s.job === 'running' ? ' disabled' : ''}>${L('به‌روزرسانی', 'Update')}</button><button class="btn btn--quiet" data-act="service" data-server="${esc(s.id)}" data-do="restart"${s.job === 'running' ? ' disabled' : ''}>${L('راه‌اندازی مجدد', 'Restart')}</button>${s.version ? `<span class="small">${L('نسخهٔ ', 'Version ')}${ltr(s.version)}</span>` : ''}</div></section>`;
    };
    const STATE = { ready: () => `<span class="ok">${L('آماده‌ست', 'Ready')}</span>`, running: () => L('در حال راه‌اندازی', 'Setting up'), failed: () => `<span class="bad">${L('اجرا نشد. اسم ایمیج رو چک کن، حذفش کن و دوباره بساز.', 'Failed. Check the image name, remove it and add it again.')}</span>`, silent: () => `<span class="bad">${L('جواب نمی‌ده', 'Not answering')}</span>` };
    const KIND = { showcase: () => L('سایت آماده', 'Ready-made'), files: () => L('فایل ZIP', 'ZIP file'), docker: () => L('ایمیج داکر', 'Docker image'), port: () => L('پورت', 'Port') };
    const HELP = {
      showcase: () => L('یه سایت ابزار فارسی که واقعاً کار می‌کنه: تقویم، تبدیل تاریخ، عدد به حروف و مرتب کردن متن. روی دامنهٔ اصلیت بذارش تا هر کی بازش کرد یه سایت معمولی ببینه، نه پنل.', 'A working site with Persian tools: calendar, date converter, numbers in words and text cleaner. Put it on your main domain, so visitors see an ordinary website and not a panel.'),
      files: () => L('فایل‌های سایتت رو ZIP کن و بفرست. باید index.html داخلش باشه.', 'Zip your site files and send them. There must be an index.html inside.'),
      docker: () => L('اسم ایمیج رو بنویس. داکر خودش نصب می‌شه و سایت جدا از بقیه اجرا می‌شه.', 'Enter the image name. Docker is installed for you and the site runs on its own.'),
      port: () => L('برای برنامه‌ای که خودت از قبل روی سرور اجرا کردی.', 'For a program you already run on the server.'),
    };
    const home = ir || (me.single ? me : null), here = home && home.id === data.me;
    const root = home && home.domain.split('.').length > 2 ? home.domain.split('.').slice(1).join('.') : '';
    const siteForm = `<div class="seg seg--four" role="group" aria-label="${L('نوع سایت', 'Site type')}">${Object.keys(KIND).map(k => `<button type="button" data-act="kind" data-kind="${k}" aria-pressed="${k === siteKind}">${KIND[k]()}</button>`).join('')}</div><p class="note">${HELP[siteKind]()}</p>
      ${siteKind === 'files' && !here ? `<p class="note">${home ? `<a href="${esc(home.panel)}#settings" target="_blank" rel="noreferrer">${L('برای فرستادن فایل، پنل سرور ایران رو باز کن', 'To send a file, open the panel of the Iran server')}</a>` : ''}</p>` : `<form class="form" data-form="${siteKind === 'files' ? 'sites/upload' : 'sites/add'}" data-server="${home ? esc(home.id) : ''}"><div class="field"><label for="sd">${L('دامنهٔ سایت', 'Site domain')}</label><input id="sd" name="domain" dir="ltr" required placeholder="example.com" value="${siteKind === 'showcase' && !(home && home.sites.some(x => x.domain === root)) ? esc(root) : ''}"></div>
        ${siteKind === 'showcase' ? `<input type="hidden" name="kind" value="showcase"><div class="field"><label for="sn">${L('اسم سایت', 'Site name')}</label><input id="sn" name="name" maxlength="60" placeholder="${L('تقویم‌نما', 'My calendar')}"></div><div class="field"><label for="sc">${L('راه تماس (ایمیل، شماره یا @اینستاگرام)', 'Contact (email, phone or @instagram)')}</label><input id="sc" name="contact" dir="ltr" maxlength="60" placeholder="hello@example.com"></div>` : ''}
        ${siteKind === 'files' ? `<div class="field"><label for="sf">${L('فایل ZIP', 'ZIP file')}</label><input id="sf" name="file" type="file" accept=".zip" required></div>` : ''}
        ${siteKind === 'docker' ? `<input type="hidden" name="kind" value="docker"><div class="field"><label for="si">${L('اسم ایمیج', 'Image name')}</label><input id="si" name="image" dir="ltr" required placeholder="nginx:alpine"></div>` : ''}
        ${siteKind === 'docker' || siteKind === 'port' ? `<div class="field field--short"><label for="sp">${siteKind === 'docker' ? L('پورت داخل ایمیج', 'Port in the image') : L('پورت', 'Port')}</label><input id="sp" name="port" dir="ltr" inputmode="numeric" required placeholder="${siteKind === 'docker' ? 80 : 3001}"></div>` : ''}
        <button class="btn btn--primary">${L('ساختن سایت', 'Create site')}</button>${error}</form>`}`;
    const sites = home ? `<section class="card"><div class="stack"><h2>${L('سایت‌های من', 'My sites')}</h2><p class="note">${L('سایت‌هات روی ', 'Your sites run on ')}${home.single ? L('همین سرور', 'this server') : L('سرور ایران', 'the Iran server')}${L(' بالا می‌آن. اول دامنه رو به آی‌پی ', '. First point the domain to ')}${ltr(home.host)}${L(' وصل کن، بعد از اینجا بسازش. SSL هم خودکار فعال می‌شه.', ', then create the site here. SSL turns on by itself.')}</p></div>
      ${home.sites.length ? `<ul class="rows">${home.sites.map(x => `<li><div class="row row--wrap"><div class="stack"><h3><a href="https://${esc(x.domain)}" target="_blank" rel="noreferrer"><bdi>${esc(x.domain)}</bdi></a></h3><p class="small">${KIND[x.kind]()}${x.kind === 'docker' ? ' ' + ltr(x.image) : x.kind === 'port' ? ' ' + ltr(x.port) : ''}${L('، ', ', ')}${STATE[x.state]()}</p></div><div class="actions"><button class="btn btn--quiet" data-act="ask" data-what="site-delete" data-server="${esc(home.id)}" data-domain="${esc(x.domain)}" data-kind="${x.kind}" aria-haspopup="dialog">${L('حذف', 'Delete')}</button></div></div></li>`).join('')}</ul>` : ''}
      <h3>${L('سایت جدید', 'New site')}</h3>${siteForm}</section>` : '';
    const safety = `<section class="card"><div class="stack"><h2>${L('پشتیبان و گزارش سرور ', 'Backup and log of ')}${title(me)}</h2><p class="note">${L('پشتیبان شامل کاربرها، کلیدها و تنظیماته، ولی فایل سایت‌ها توش نیست. جای امنی نگهش دار. با برگردوندنش، تنظیمات فعلی جایگزین می‌شه.', 'The backup holds users, keys and settings, but not the files of your sites. Keep it somewhere safe. Restoring it replaces the current settings.')}</p></div>
      <div class="actions"><a class="btn" href="api/backup" download>${L('دانلود پشتیبان', 'Download backup')}</a><button class="btn btn--quiet" data-act="logs">${logs ? L('بستن گزارش', 'Close log') : L('گزارش سرور', 'Server log')}</button></div>
      <form class="form" data-form="restore"><div class="field"><label for="rf">${L('برگردوندن پشتیبان', 'Restore a backup')}</label><input id="rf" name="file" type="file" accept=".gz,.tgz" required></div><button class="btn">${L('برگردوندن', 'Restore')}</button>${error}</form>
      ${logs ? `<pre class="code code--log">${esc(logs)}</pre>` : ''}</section>`;
    const names = `<section class="card"><div class="stack"><h2>${L('اسم کانفیگ‌ها و پیام آماده', 'Config names and ready message')}</h2><p class="note">${L('کانفیگ‌ها با این قالب توی برنامهٔ کاربر دیده می‌شن. {user} اسم کاربره و باید باشه. {server} و {protocol} رو هم می‌تونی هر جا خواستی بذاری؛ اگه نذاری آخر اسم میان.', 'How configs are called in the user\'s app. {user} is the name of the user and is required. Put {server} and {protocol} where you like, otherwise they go at the end.')}</p></div>
      <form class="form" data-form="label"><div class="field"><label for="label">${L('قالب اسم', 'Name template')}</label><input id="label" name="text" dir="ltr" maxlength="60" autocomplete="off" value="${esc(data.label)}" placeholder="@Alirewa - {user}" required></div><div class="field"><label for="support">${L('پشتیبانی، برای پیام آماده', 'Support, for the ready message')}</label><input id="support" name="support" dir="ltr" maxlength="60" autocomplete="off" value="${esc(data.support)}" placeholder="@username"></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form><p class="small">${L('نمونه: ', 'Example: ')}<bdi id="label-show" dir="ltr">${esc(configName(data.label, sample()))}</bdi></p></section>`;
    const home_ = data.servers.find(s => known(s) && s.bot), b = home_ && home_.bot, WRONG = { token: L('تلگرام توکن رو قبول نمی‌کنه. توکن تازه رو پایین وارد کن.', 'Telegram refuses the token. Enter a new one below.'), busy: L('یه برنامهٔ دیگه داره از همین ربات استفاده می‌کنه.', 'Another program is using this bot.'), offline: L('تلگرام الان جواب نمی‌ده.', 'Telegram does not answer now.') };
    const robot = `<section class="card"><div class="stack"><h2>${L('ربات تلگرام', 'Telegram bot')}</h2><p class="note">${b ? `<a href="https://t.me/${esc(b.name)}" target="_blank" rel="noreferrer">${ltr('@' + b.name)}</a>${L('، ', ', ')}${n(b.users)}${L(' نفر وصل شدن', b.users === 1 ? ' person connected' : ' people connected')}` : L('کاربر لینک اشتراکش رو برای ربات می‌فرسته و حجم و روزش رو همیشه می‌بینه. تو هم پنل رو از تلگرام مدیریت می‌کنی.', 'Users send the bot their subscription link and always see what is left. You manage the panel from Telegram.')}</p></div>
      ${b ? `${b.error ? `<p class="callout callout--warn">${WRONG[b.error] || ''}</p>` : ''}<form class="form" data-form="bot/set" data-server="${esc(home_.id)}"><div class="field field--short"><label for="bot-days">${L('هشدار، روز مونده', 'Warn at days left')}</label><input id="bot-days" name="days" dir="ltr" inputmode="numeric" autocomplete="off" value="${b.days}"></div><div class="field field--short"><label for="bot-percent">${L('هشدار، درصد حجم', 'Warn at % of data')}</label><input id="bot-percent" name="percent" dir="ltr" inputmode="numeric" autocomplete="off" value="${b.percent}"></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form>
        <form class="form form--tall" data-form="bot/say" data-server="${esc(home_.id)}"><div class="field"><label for="bot-text">${L('اطلاعیه برای همهٔ وصل‌شده‌ها', 'Announcement to everyone connected')}</label><textarea id="bot-text" name="text" rows="3" maxlength="2000" dir="auto" required></textarea></div><button class="btn">${L('فرستادن', 'Send')}</button>${error}</form>`
        : ''}${botForm(home_, b)}</section>`;
    return `<div class="pair">${data.servers.map(card).join('')}</div>${sites}${foreign().length ? robot : ''}${names}
      <section class="card"><div class="stack"><h2>${L('ورود به پنل', 'Panel login')}</h2><p class="note">${data.servers.length > 1 ? L('برای همهٔ سرورها یکیه.', 'The same on every server.') : ''}</p></div><form class="form" data-form="password"><div class="field"><label for="u">${L('نام کاربری', 'Username')}</label><input id="u" name="user" dir="ltr" autocomplete="username" value="${esc(data.user)}" required></div><div class="field"><label for="old">${L('رمز فعلی', 'Current password')}</label><input id="old" name="old" type="password" dir="ltr" autocomplete="current-password" required></div><div class="field"><label for="new">${L('رمز جدید، حداقل ۱۰ کاراکتر', 'New password, 10 or more characters')}</label><input id="new" name="new" type="password" dir="ltr" autocomplete="new-password" minlength="10" required></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form></section>${safety}`;
  },
};
const guardCard = () => `<section class="card"><div class="stack"><h2>${L('محافظت از کاربرها', 'Protection for users')}</h2><p class="note">${L('برای همهٔ کاربرها و روی همهٔ سرورها اعمال می‌شه. آدرس ناامن قبل از باز شدن بسته می‌شه.', 'For every user, on every server. An unsafe address is stopped before it opens.')}</p></div>
  ${[['bad', L('سایت‌های آلوده، فیشینگ و ماینر مخفی', 'Malware, phishing and hidden miners'), L('فهرستش هر روز به‌روز می‌شه', 'The list is updated every day')], ['ads', L('تبلیغات و ردیاب‌ها', 'Ads and trackers'), L('حجم کمتری مصرف می‌شه. اگه برنامه‌ای درست کار نکرد، خاموشش کن', 'Saves data. Turn it off if an app stops working')]].map(([k, name, about]) => `<div class="row"><div class="stack"><strong>${name}</strong><p class="small">${about}</p></div><button class="switch" role="switch" aria-checked="${data.guard[k]}" aria-label="${name}" data-act="guard" data-key="${k}"></button></div>`).join('')}</section>`;
const botForm = (home, b) => {
  const at = home || foreign().find(s => known(s) && s.online);
  if (!at) return `<p class="note">${L('سرور خارج الان جواب نمی‌ده.', 'The foreign server does not answer now.')}</p>`;
  const form = `<form class="form" data-form="bot/create" data-server="${esc(at.id)}"><div class="field"><label for="bot-token">${L('توکن ربات، از ', 'Bot token, from ')}${ltr('@BotFather')}</label><input id="bot-token" name="token" type="password" dir="ltr" autocomplete="off" placeholder="${b ? L('خالی یعنی همون قبلی', 'Empty keeps the current one') : '123456:ABC...'}"${b ? '' : ' required'}></div><div class="field"><label for="bot-admins">${L('آیدی عددی مدیر، از ', 'Numeric ID of the admin, from ')}${ltr('@userinfobot')}</label><input id="bot-admins" name="admins" dir="ltr" inputmode="numeric" autocomplete="off" value="${b ? esc(b.admins.join(', ')) : ''}" placeholder="123456789" required></div><button class="btn${b ? '' : ' btn--primary'}">${b ? L('ذخیره', 'Save') : L('ساختن ربات', 'Create the bot')}</button>${error}</form>`;
  return b ? `<details class="more"><summary>${L('توکن و مدیرها', 'Token and admins')}</summary>${form}<button class="btn btn--quiet bad" data-act="ask" data-what="bot-remove" aria-haspopup="dialog" data-server="${esc(at.id)}">${L('حذف ربات', 'Remove the bot')}</button></details>` : form;
};
const sample = () => data.people.length ? data.people[0].name : 'me';
view.addEventListener('input', e => { dirty = true; if (e.target.id === 'label') $('#label-show').textContent = configName(e.target.value, sample()); }); // half-filled forms survive the refresh
function draw() {
  dirty = false;
  details = '';
  const key = SCREENS[location.hash.slice(1)] ? location.hash.slice(1) : 'overview';
  $('#side').innerHTML = `${brand}<nav class="nav" aria-label="${L('بخش‌ها', 'Sections')}">${Object.keys(SCREENS).map(k => `<a href="#${k}"${k === key ? ' aria-current="page"' : ''}>${icon(k)}${TITLES[k]()}</a>`).join('')}</nav><div class="tools">${tools()}<button type="button" data-tool="logout" class="bad">${icon('out')}<span>${L('خروج', 'Sign out')}</span></button></div>`;
  document.title = TITLES[key]() + ' | AlirewaPanel';
  if (failed) {
    view.innerHTML = `<section class="card"><h1>${L('پنل به سرور وصل نمی‌شه', 'The panel cannot reach the server')}</h1><p class="note">${esc(failed[lang])}</p><div class="actions"><button class="btn btn--primary" data-act="retry">${L('دوباره', 'Try again')}</button></div></section>`;
    return;
  }
  view.innerHTML = data ? (key === 'overview' || key === 'users' ? '' : `<h1>${TITLES[key]()}</h1>`) + SCREENS[key]() : `<div class="card" aria-busy="true"><span class="sk sk--title"></span>${sk('wide')}${sk('wide')}</div><div class="pair">${`<div class="card" aria-busy="true"><div class="gauges">${'<div class="gauge"><span class="sk sk--ring"></span></div>'.repeat(3)}</div>${sk('wide')}</div>`.repeat(2)}</div>`;
  decorate(view);
  showDetails();
}
// Plain buttons get the icon of what they do.
const ACT_ICON = { copy: 'copy', test: 'refresh', reset: 'refresh', token: 'key', scan: 'search', logs: 'log', delete: 'trash', 'site-delete': 'trash', 'server-remove': 'trash', forget: 'trash', retry: 'refresh' };
const FORM_ICON = { 'people/add': 'plus', 'tunnel/add': 'plus', 'sites/add': 'plus', 'sites/upload': 'upload', restore: 'upload', domain: 'globe', 'bot/say': 'send' };
function decorate(view) {
  view.querySelectorAll('.btn[data-act]').forEach(b => addIcon(b, b.dataset.act === 'service' ? (b.dataset.do === 'update' ? 'update' : 'refresh') : ACT_ICON[b.dataset.act]));
  view.querySelectorAll('a.btn[download]').forEach(b => addIcon(b, 'download'));
  view.querySelectorAll('form[data-form]').forEach(f => addIcon(f.querySelector('.btn:not([type="button"])'), FORM_ICON[f.dataset.form] || 'save'));
}

// ---------------------------------------------------------------- actions
async function act(path, body, button, done) {
  busy = true;
  if (button) { button.disabled = true; button.classList.add('busy'); }
  try {
    data = await call(path, body);
    if (done) say(done);
    document.activeElement.blur();
    draw();
    return true;
  } catch (e) {
    if (button) { button.disabled = false; button.classList.remove('busy'); }
    if (e.message) {
      const slot = button && button.form && button.form.querySelector('.error');
      if (slot) { slot.textContent = e.text[lang]; slot.hidden = false; } else say(e.text[lang]);
    }
    return false;
  } finally {
    busy = false;
  }
}
async function testAll() {
  testing = true;
  draw();
  const live = data.servers.filter(s => s.online);
  const r = await Promise.allSettled(live.map(s => call('test', { server: s.id })));
  testing = false;
  const bad = r.find(x => x.status === 'rejected');
  say(bad ? bad.reason.text[lang] : L('تست تموم شد', 'Test finished'));
  refresh();
}
const onAct = async e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const d = b.dataset, done = L('انجام شد', 'Done');
  switch (d.act) {
    case 'copy': return copyText(d.text);
    case 'links': return askLinks(person(d.id));
    case 'activity': return askActivity(d.id);
    case 'activity-tab': seen.tab = d.tab; return drawActivity();
    case 'activity-log':
      b.disabled = true;
      await act('people/log', { id: d.id });
      return seen && drawActivity();
    case 'activity-clear':
      b.disabled = true;
      await Promise.allSettled(data.servers.filter(s => known(s) && s.online).map(s => call('activity/clear', { server: s.id, id: d.id })));
      return seen && askActivity(d.id);
    case 'free': {
      const m = data.servers.find(s => s.id === d.server).traffic.month;
      return ask(L('ترافیک رایگان ماه', 'Free traffic of the month'), `<p class="note">${L('آروان ماهی ۲۵۰ گیگ دریافت رو برای کل حساب رایگان می‌ده و بقیه‌ش رو از کیف پول کم می‌کنه. اینجا فقط مصرف همین سرور شمرده می‌شه؛ اگه سرور دیگه‌ای هم داری، عدد کمتری بنویس.', 'ArvanCloud gives an account 250 GB of received traffic a month and charges the wallet for the rest. Only this server is counted here, so enter less if you have other servers.')}</p>
        <form class="form" data-form="free" data-server="${esc(d.server)}"><div class="field"><label for="free-gb">${L('سقف رایگان (گیگ)', 'Free amount (GB)')}</label><input id="free-gb" name="gb" dir="ltr" inputmode="decimal" autocomplete="off" value="${m.free || ''}"></div><button class="btn btn--primary">${icon('save')}${L('ذخیره', 'Save')}</button>${error}</form>`);
    }
    case 'retry': return refresh();
    case 'test': return testAll();
    case 'use': return act('tunnel/use', { server: 'iran', path: d.path }, b, done);
    case 'exit': return act('tunnel/exit', { server: 'iran', exit: d.exit }, b, done);
    case 'open-tunnel': return act('tunnel/open', {}, b, done);
    case 'toggle': return act('people/toggle', { id: d.id }, b);
    case 'details':
      shown = d.id; draw();
      popup.className = 'popup popup--wide';
      return popup.showModal();
    case 'qr': return showCode(d.label, d.src, d.text);
    case 'ask': return ask(...ASK[d.what](d).map((x, i) => i === 1 ? `<p class="note">${x}</p>` : x));
    case 'guard': return act('guard', { key: d.key }, b);
    case 'protocol': return act('protocol', { server: d.server, key: d.key }, b);
    case 'clean': return act('clean', { server: d.server, clean: d.ip }, b, done);
    case 'scan':
      scanning = true; draw();
      await act('scan', { server: 'iran' }, null);
      scanning = false; return draw();
    case 'new-user': return newUser();
    case 'pick': picked[d.id] = d.from; return draw();
    case 'kind': siteKind = d.kind; return draw();
    case 'service': return act('service', { server: d.server, do: d.do }, b, L('شروع شد. پنل ممکنه یکی دو دقیقه قطع بشه.', 'Started. The panel may be away for a minute or two.'));
    case 'logs':
      if (logs) { logs = ''; return draw(); }
      try { logs = (await call('logs')).text || '-'; draw(); } catch (err) { if (err.message) say(err.text[lang]); }
      return;
    case 'token':
      try { token = (await call('token')).token; draw(); } catch (err) { if (err.message) say(err.text[lang]); }
  }
};
view.addEventListener('click', onAct);
popup.addEventListener('click', onAct);
question.addEventListener('click', onAct);
code.addEventListener('click', onAct);
document.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, body = Object.fromEntries(new FormData(f));
  if (f.id === 'login-form') {
    const err = f.querySelector('.error');
    err.hidden = true;
    try { await call('login', body); speak(localStorage.lang || 'en'); refresh(); } catch (x) { err.textContent = x.text[lang]; err.hidden = false; }
    return;
  }
  if (f.dataset.id) body.id = f.dataset.id;
  if (f.dataset.server) body.server = f.dataset.server;
  if (f.dataset.form === 'restore') return act('restore', body.file, f.querySelector('button'), L('داره برمی‌گرده. یه دقیقه دیگه دوباره وارد شو.', 'Restoring. Sign in again in a minute.'));
  if (f.dataset.form === 'sites/upload') {
    say(L('در حال آپلود', 'Uploading'));
    return act('sites/upload?domain=' + encodeURIComponent(body.domain), body.file, f.querySelector('button'), L('سایت ساخته شد', 'Site created'));
  }
  const ok = await act(f.dataset.form, body, f.querySelector('button'), L('انجام شد', 'Done'));
  if (ok && f.dataset.form === 'people/add') popup.close();
  if (ok && f.closest('#ask')) question.close();
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-tool]');
  if (!b) return;
  const root = document.documentElement;
  if (b.dataset.tool === 'logout') { await call('logout', {}).catch(() => {}); return login(); }
  if (b.dataset.tool === 'theme') root.dataset.theme = localStorage.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  else speak(localStorage.lang = lang === 'fa' ? 'en' : 'fa');
  $('#login').hidden ? draw() : login();
});
addEventListener('hashchange', () => { token = ''; draw(); scrollTo(0, 0); view.focus(); });
draw();
refresh();
const calm = () => data && !document.hidden && !testing && !scanning && !busy;
setInterval(() => { if (calm()) refresh(); }, 15000);
// Between two full refreshes only who is online and the load of the servers are asked for,
// and only the pieces that changed are replaced. Nothing else on the page moves.
async function beat() {
  if (calm() && !failed) {
    try {
      const now = await call('live'), before = data;
      if (calm() && before === data) {
        now.servers.forEach(x => { const s = data.servers.find(y => y.id === x.id); if (s && known(s)) Object.assign(s, x); });
        data.people.forEach(p => Object.assign(p, now.people[p.id]));
        patch();
      }
    } catch { /* the full refresh says what is wrong */ }
  }
  setTimeout(beat, 2000);
}
function patch() {
  const key = SCREENS[location.hash.slice(1)] ? location.hash.slice(1) : 'overview', fresh = document.createElement('template');
  if (key !== 'overview' && key !== 'users') return;
  fresh.innerHTML = SCREENS[key]();
  fresh.content.querySelectorAll('[data-live]').forEach(b => {
    const a = view.querySelector(`[data-live="${CSS.escape(b.dataset.live)}"]`);
    if (a && !a.contains(document.activeElement) && !a.isEqualNode(b)) a.replaceWith(b);
  });
}
beat();
