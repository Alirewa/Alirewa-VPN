'use strict';
const $ = s => document.querySelector(s);
const view = $('#view'), toast = $('#toast');
let lang = localStorage.lang === 'en' ? 'en' : 'fa';
const L = (fa, en) => lang === 'fa' ? fa : en;
let data = null, failed = null, timer, busy = false, token = '', qrShown = '', testing = false, scanning = false, siteKind = 'showcase', logs = '', adding = false, dirty = false;
const picked = {};
const open = new Set(), confirming = new Set();

// ---------------------------------------------------------------- words
const NAME = { reality: 'Reality', ws: 'WebSocket', xhttp: 'XHTTP', hysteria: 'Hysteria2', wireguard: 'WireGuard', shadowsocks: 'Shadowsocks' };
const method = k => k === 'reverse' ? L('معکوس', 'Reverse') : `<bdi>${NAME[k] || esc(k)}</bdi>`;
const ABOUT = {
  reality: () => L('شبیه باز کردن یه سایت معمولیه. اول اینو امتحان کن', 'Looks like a visit to an ordinary site. First choice'),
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
  while (b >= 1000 && i < 4) { b /= 1000; i++; }
  return n(b, i < 2 ? 0 : 1) + ' ' + u[i];
}
function span(sec) {
  const m = Math.max(1, Math.round(sec / 60));
  return m < 60 ? n(m) + L(' دقیقه', ' min') : m < 1440 ? n(Math.round(m / 60)) + L(' ساعت', ' h') : n(Math.round(m / 1440)) + L(' روز', ' d');
}
const ago = t => span(Date.now() / 1000 - t) + L(' پیش', ' ago');

const MARK = '<svg viewBox="0 0 28 20" aria-hidden="true"><path d="M5 15C9 15 9 5 14 5s5 10 9 10" fill="none" stroke="currentColor" stroke-width="2.5"/><circle cx="4" cy="15" r="4" fill="currentColor"/><circle cx="24" cy="15" r="4" fill="currentColor"/></svg>';
const brand = `<p class="brand">${MARK}<bdi>AlirewaPanel</bdi></p>`;
const mark = (ok, text) => `<span class="mark ${ok ? 'ok' : 'bad'}">${icon(ok ? 'yes' : 'no')}${text}</span>`;
const tools = () => `<button type="button" data-tool="lang">${icon('lang')}<span>${L('English', 'فارسی')}</span></button>
  <button type="button" data-tool="theme">${icon('theme')}<span>${document.documentElement.dataset.theme === 'dark' ? L('تم روشن', 'Light theme') : L('تم تیره', 'Dark theme')}</span></button>`;

// ---------------------------------------------------------------- talking to the server
function say(text) {
  toast.textContent = text;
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
  data = null;
  $('#app').hidden = true;
  const box = $('#login');
  box.hidden = false;
  box.innerHTML = `<form class="card" id="login-form">${brand}<h1>${L('ورود به پنل', 'Sign in')}</h1>
    <div class="field"><label for="user">${L('نام کاربری', 'Username')}</label><input id="user" name="user" dir="ltr" autocomplete="username" autocapitalize="none" required></div>
    <div class="field"><label for="pw">${L('رمز عبور', 'Password')}</label><input id="pw" name="password" type="password" dir="ltr" autocomplete="current-password" required></div>
    <p class="error" role="alert" hidden></p><button class="btn btn--primary">${L('ورود', 'Sign in')}</button>
    <p class="small">${L('رمز یادت رفته؟ روی سرور بزن', 'Forgot it? On the server, run')} <bdi><code>Alirewa reset</code></bdi></p></form><div class="tools">${tools()}</div>`;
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
  if (!(view.contains(document.activeElement) && document.activeElement.matches('input')) && !dirty) draw(); // never redraw under typing
}

// ---------------------------------------------------------------- pieces
const iran = () => data.servers.find(s => s.role === 'iran');
const foreign = () => data.servers.filter(s => s.role === 'foreign');
const title = s => s.single ? L('سرور من', 'My server') : s.role === 'iran' ? L('ایران', 'Iran') : L('خارج', 'Foreign') + (foreign().length > 1 ? ` <bdi>${esc(s.id)}</bdi>` : '');
const known = s => s.machine !== undefined;
const error = '<p class="error" role="alert" hidden></p>';
const away = s => `<p class="note">${s.age === null ? L('این سرور هنوز وصل نشده', 'No word from this server yet') : L('آخرین بار ', 'Last seen ') + (s.age ? span(s.age) : '') + L(' پیش وصل بود', ' ago')}</p>`;
const sum = pid => data.servers.filter(known).reduce((a, s) => {
  const u = s.usage[pid];
  return u ? { total: a.total + u.up + u.down, seen: Math.max(a.seen, u.seen), online: a.online || (s.online && u.online) } : a;
}, { total: 0, seen: 0, online: false });
const testButton = () => `<button class="btn" data-act="test"${testing ? ' disabled' : ''}>${testing ? L('در حال تست', 'Testing') : L('تست دوباره', 'Test again')}</button>`;
function best(t) {
  const up = t.paths.filter(p => p.ms !== null);
  return t.mode === 'auto' ? up.sort((a, b) => a.ms - b.ms)[0] : t.paths.find(p => p.tag === t.mode);
}
function health() {
  const ir = iran(), out = foreign();
  if (ir && known(ir) && ir.online) {
    const t = ir.tunnel;
    if (!t.servers.length) return ['warn', L('سرور خارج نداری', 'No foreign server'), L('سایت‌های فیلتر باز نمی‌شن. توی بخش تانل، توکن سرور خارج رو اضافه کن.', 'Filtered sites stay closed. Add the foreign server token under Tunnel.')];
    if (t.exit === 'direct') return ['warn', L('تانل خاموشه', 'Tunnel is off'), L('سرور ایران الان با اینترنت ایران کار می‌کنه و فیلترینگ رو رد نمی‌کنه.', 'The Iran server uses Iranian internet directly, so filtering stays.')];
    if (!t.checked) return ['warn', L('داریم مسیرها رو چک می‌کنیم', 'Checking the paths'), ''];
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
  let h = stop('phone', L('کاربران', 'Users'), count ? n(count) + L(' نفر وصل', ' online') : L('کسی وصل نیست', 'nobody online'), count ? 'stop--on' : '');
  if (!ir) return `<div class="route">${h}${wire('wire--on')}${stop('server', title(out[0]), ltr(out[0].host), 'stop--on')}${wire('wire--on')}${stop('globe', L('اینترنت', 'Internet'), L('آزاد', 'open'), 'stop--on')}</div>`;
  const t = known(ir) ? ir.tunnel : null, live = ir.online && t;
  h += wire(live ? 'wire--on' : 'wire--off') + stop('server', L('ایران', 'Iran'), ltr(ir.host), live ? 'stop--on' : 'stop--off');
  if (live && (t.exit === 'direct' || !t.servers.length)) return `<div class="route">${h}${wire('wire--on')}${stop('globe', L('اینترنت ایران', 'Iranian internet'), L('فیلترشده', 'filtered'))}</div>`;
  const p = live && t.exit_ip ? best(t) : null, good = live && t.exit_ip;
  const end = (good && out.find(s => p && s.id === p.server)) || out[0] || { host: t ? t.servers[0].ip : '' };
  return `<div class="route">${h}${wire(good ? 'wire--on' : 'wire--off', p ? `${method(p.method)}${p.ms ? L('، ', ', ') + ms(p.ms) : ''}` : good ? '' : L('قطع', 'down'))}${stop('server', L('خارج', 'Foreign'), ltr(end.host), good || data.me !== 'iran' ? 'stop--on' : '')}${wire(good ? 'wire--on' : 'wire--off')}${stop('globe', L('اینترنت', 'Internet'), good ? L('آزاد', 'open') : L('قطع', 'down'), good ? 'stop--on' : 'stop--off')}</div>`;
}
function gauge(label, pct, extra) {
  const c = 2 * Math.PI * 42;
  return `<div class="gauge${pct >= 90 ? ' gauge--full' : pct >= 75 ? ' gauge--high' : ''}"><svg viewBox="0 0 100 100" role="img" aria-label="${label} ${n(pct)}${L('٪', '%')}"><circle class="track" cx="50" cy="50" r="42"/>
    <circle class="fill" cx="50" cy="50" r="42" transform="rotate(-90 50 50)" stroke-dasharray="${Math.max(0.1, c * pct / 100).toFixed(1)} ${c.toFixed(1)}"/><text x="50" y="50">${n(pct)}${L('٪', '%')}</text></svg>
    <strong>${label}</strong><span class="small num">${extra}</span></div>`;
}
function serverCard(s) {
  const head = `<div class="head"><h2>${title(s)}</h2>${s.online ? `<span class="small">${ltr(s.host)}</span>` : `<span class="bad">${L('در دسترس نیست', 'Unreachable')}</span>`}</div>`;
  if (!known(s) || !s.online) return `<section class="card">${head}${away(s)}</section>`;
  const m = s.machine, count = Object.values(s.usage).filter(u => u.online).length;
  return `<section class="card">${head}<div class="gauges">${gauge(L('پردازنده', 'CPU'), m.cpu || 0, L('روشن از ', 'up ') + span(m.uptime || 60))}${gauge(L('رم', 'RAM'), m.ram || 0, size(m.ram_total || 0))}${gauge(L('دیسک', 'Disk'), m.disk || 0, size(m.disk_total || 0))}</div>
    <dl class="facts"><div><dt>${L('دریافت در ثانیه', 'Download')}</dt><dd class="num">${size(m.rx || 0)}${L('', '/s')}</dd></div><div><dt>${L('ارسال در ثانیه', 'Upload')}</dt><dd class="num">${size(m.tx || 0)}${L('', '/s')}</dd></div><div><dt>${L('وصل به این سرور', 'Connected here')}</dt><dd class="num">${n(count)}${L(' نفر', '')}</dd></div></dl></section>`;
}
function siteTest() {
  const s = iran() && known(iran()) && iran().online && iran().test.at ? iran() : data.servers.find(x => x.id === data.me), t = s.test;
  const head = `<div class="head"><div class="stack"><h2>${L('سایت‌های فیلتر باز می‌شن؟', 'Does it get past filtering?')}</h2>${t.at ? `<p class="small">${s.role === 'iran' ? L('تست از داخل سرور ایران، ', 'From inside the Iran server, ') : L('از سرور خارج، ', 'From the foreign server, ')}${ago(t.at)}</p>` : ''}</div>${testButton()}</div>`;
  if (!t.at) return `<section class="card">${head}<p class="note">${L('اولین تست یکی دو دقیقه بعد از روشن شدن پنل انجام می‌شه.', 'The first test runs a minute or two after the panel starts.')}</p></section>`;
  return `<section class="card">${head}<table><thead><tr><th scope="col">${L('سایت', 'Site')}</th><th scope="col">${L('بدون وی‌پی‌ان', 'Without VPN')}</th><th scope="col">${L('با وی‌پی‌ان', 'With VPN')}</th></tr></thead><tbody>${t.sites.map(x => `<tr><th scope="row">${SITE[x.key]()}</th><td>${mark(x.direct, x.direct ? L('باز', 'Open') : L('بسته', 'Blocked'))}</td><td>${mark(x.vpn, x.vpn ? L('باز', 'Open') : L('بسته', 'Blocked'))}</td></tr>`).join('')}</tbody></table></section>`;
}

// ---------------------------------------------------------------- screens
const TITLES = { overview: () => L('وضعیت', 'Status'), users: () => L('کاربران', 'Users'), tunnel: () => L('تانل', 'Tunnel'), protocols: () => L('پروتکل‌ها', 'Protocols'), settings: () => L('تنظیمات', 'Settings') };
const avatar = (p, on) => `<span class="avatar${on ? ' avatar--on' : ''}" aria-hidden="true">${esc([...p.name][0].toUpperCase())}</span>`;
const devices = x => n(x) + L(' دستگاه', x === 1 ? ' device' : ' devices');
// Everyone who is connected right now, on any server.
function onlineStrip() {
  const on = data.people.filter(p => sum(p.id).online);
  return `<section class="online" aria-label="${L('کاربرهای آنلاین', 'Online users')}"><h2>${on.length ? n(on.length) + L(' نفر الان وصله', ' online now') : L('الان کسی وصل نیست', 'Nobody is online now')}</h2>${on.length ? `<ul>${on.map(p => `<li><a href="#users">${avatar(p, true)}<bdi>${esc(p.name)}</bdi><span class="small num">${devices(Math.max(1, p.devices.filter(d => d.ok).length))}</span></a></li>`).join('')}</ul>` : ''}</section>`;
}
const SCREENS = {
  overview() {
    const [kind, text, more] = health(), closed = foreign().filter(known).flatMap(s => iran() && s.online ? s.closed : []);
    return `<section class="card"><div class="stack"><h1 class="${kind === 'bad' ? 'bad' : ''}">${text}</h1>${more ? `<p class="note">${more}</p>` : ''}</div>${routeLine()}</section>${onlineStrip()}
      ${closed.length ? `<p class="callout callout--warn">${L('این پورت‌های سرور ایران بسته‌ست. توی فایروال آروان بازشون کن:', 'These ports of the Iran server are closed from outside. Open them in the ArvanCloud firewall:')} ${ltr('TCP ' + closed.join(', '))}</p>` : ''}
      <div class="pair">${data.servers.map(serverCard).join('')}</div>${siteTest()}`;
  },
  users() {
    const at = iran() && known(iran()) ? iran() : data.servers.find(s => s.id === data.me);
    const trusted = [at, ...data.servers].find(s => known(s) && s.online && s.domain && s.cert);
    const limitFields = (id, gb, days) => `<div class="field field--short"><label for="gb${id}">${L('حجم (گیگابایت)', 'Data (GB)')}</label><input id="gb${id}" name="gb" dir="ltr" inputmode="decimal" placeholder="${L('نامحدود', 'Unlimited')}" value="${gb}"></div><div class="field field--short"><label for="days${id}">${L('مدت (روز)', 'Days')}</label><input id="days${id}" name="days" dir="ltr" inputmode="numeric" placeholder="${L('نامحدود', 'Unlimited')}" value="${days}"></div>`;
    const more = (id, p) => `<div class="field field--short"><label for="dev${id}">${L('تعداد دستگاه', 'Devices')}</label><input id="dev${id}" name="devices" dir="ltr" inputmode="numeric" placeholder="${L('نامحدود', 'Unlimited')}" value="${p ? p.limit || '' : 2}"></div>
      <div class="checks"><label><input type="checkbox" name="wait" value="1"${p && p.wait ? ' checked' : ''}>${L('روزها از اولین اتصال حساب بشه', 'Count the days from the first connection')}</label><label><input type="checkbox" name="monthly" value="1"${p && p.monthly ? ' checked' : ''}>${L('حجم هر ۳۰ روز از نو شروع بشه', 'Renew the data every 30 days')}</label></div>`;
    const tool = (i, label, attrs) => `<button type="button" class="ibtn" title="${label}" aria-label="${label}" ${attrs}>${icon(i)}</button>`;
    const where = id => { const s = data.servers.find(x => x.id === id); return s ? title(s) : esc(id); };
    const DATE = new Intl.DateTimeFormat(L('fa-IR-u-ca-persian', 'en-GB'), { day: 'numeric', month: 'long' });
    const people = [...data.people].sort((a, b) => sum(b.id).online - sum(a.id).online); // online first
    const rows = people.map(p => {
      const u = sum(p.id), un = open.has(p.id), left = p.expires ? Math.max(0, Math.ceil((p.expires - Date.now() / 1000) / 86400)) : p.wait || null, used = p.devices.filter(d => d.ok).length, cut = p.devices.length - used;
      const rest = Math.max(0, p.quota - p.used), low = p.quota && rest <= p.quota / 10;
      const page = (trusted || at).pages + p.token, sub = trusted ? `${trusted.pages}${p.token}/sub` : '';
      const state = !p.on ? L('خاموش', 'Off') : !p.active ? `<span class="bad">${L('اعتبارش تموم شده', 'Plan ended')}</span>` : u.online ? `<span class="ok">${L('وصله', 'Online')}${used ? L('، ', ', ') + devices(used) : ''}</span>${cut ? ` <span class="bad">${L('، ', ', ')}${n(cut)}${L(' دستگاه اضافه بسته شد', ' over the limit')}</span>` : ''}` : u.seen ? ago(u.seen) : L('هنوز وصل نشده', 'Never connected');
      const volume = p.quota ? `<div class="left"><strong>${size(rest)}</strong><span class="small">${L('مونده از ', 'left of ')}${size(p.quota)}</span></div><progress class="${low ? 'low' : ''}" value="${rest}" max="${p.quota}" aria-label="${L('حجم باقی‌مونده', 'Data left')}"></progress>`
        : `<div class="left"><strong>${L('نامحدود', 'Unlimited')}</strong></div><span class="small">${L('مصرف: ', 'Used: ')}${size(p.used)}</span>`;
      const time = left === null ? `<div class="left"><strong>${L('نامحدود', 'Unlimited')}</strong></div>` : `<div class="left"><strong class="${left <= 3 ? 'bad' : ''}">${n(left)}${L(' روز', left === 1 ? ' day' : ' days')}</strong></div><span class="small">${p.wait ? L('از اولین اتصال', 'from the first connection') : L('تا ', 'until ') + DATE.format(new Date(p.expires * 1000))}</span>`;
      const buttons = confirming.has(p.id) ? `<span>${L('حذف بشه؟', 'Delete?')}</span><button class="btn btn--danger" data-act="delete" data-id="${p.id}">${L('آره، حذف کن', 'Yes, delete')}</button><button class="btn btn--quiet" data-act="keep" data-id="${p.id}">${L('نه', 'No')}</button>`
        : `<button class="btn" data-act="copy" data-text="${esc(page)}"${p.on ? '' : ' disabled'}>${icon('link')}${L('کپی لینک کاربر', 'Copy user link')}</button>${tool('trash', L('حذف', 'Delete'), `data-act="ask" data-id="${p.id}"`)}<button type="button" class="ibtn ibtn--fold" aria-label="${L('جزئیات', 'Details')} ${esc(p.name)}" title="${L('جزئیات', 'Details')}" data-act="unfold" data-id="${p.id}" aria-expanded="${un}">${icon('down')}</button>`;
      const row = `<tr class="user${p.on ? '' : ' off'}"><th scope="row"><div class="who">${avatar(p, u.online)}<div class="stack"><h3><bdi>${esc(p.name)}</bdi></h3><span class="small">${state}</span></div></div></th>
        <td class="num" data-label="${L('حجم', 'Data')}">${volume}</td><td class="num" data-label="${L('زمان', 'Time')}">${time}</td>
        <td class="user-on"><button class="switch" role="switch" aria-checked="${p.on}" aria-label="${L('فعال بودن ', 'Enable ')}${esc(p.name)}" data-act="toggle" data-id="${p.id}"></button></td><td class="user-do"><div class="actions">${buttons}</div></td></tr>`;
      if (!un) return row;
      const io = data.servers.filter(known).reduce((a, s) => { const x = s.usage[p.id]; return x ? [a[0] + x.down, a[1] + x.up] : a; }, [0, 0]);
      const g = p.groups.find(x => x.from === picked[p.id]) || p.groups[0], name = x => x.from === 'iran' ? L('از طریق ایران', 'Through Iran') : L('مستقیم به خارج', 'Direct') + (p.groups.length > 2 ? ` <bdi>${esc(x.from)}</bdi>` : '');
      const code = (id, label) => qrShown === id ? `<img class="qr" alt="${L('کد QR', 'QR code')} ${label}" src="api/qr/${id}.svg">` : '';
      const qr = id => tool('qr', L('کد QR', 'QR code'), `data-act="qr" data-id="${id}" aria-expanded="${qrShown === id}"`);
      return row + `<tr class="detail"><td colspan="5"><div class="detail-grid">
        <section class="stack stack--wide"><h4>${icon('data')}${L('حجم و زمان', 'Data and time')}</h4>
          <dl class="facts facts--plain"><div><dt>${L('کل مصرف', 'Used')}</dt><dd class="num">${size(p.used)}</dd></div><div><dt>${L('دانلود', 'Download')}</dt><dd class="num">${size(io[0])}</dd></div><div><dt>${L('آپلود', 'Upload')}</dt><dd class="num">${size(io[1])}</dd></div></dl>
          <form class="form" data-form="people/edit" data-id="${p.id}">${limitFields(p.id, p.quota ? p.quota / 1e9 : '', left === null ? '' : left)}${more(p.id, p)}<button class="btn">${L('ذخیره', 'Save')}</button><button type="button" class="btn btn--quiet" data-act="reset" data-id="${p.id}">${L('صفر کردن مصرف', 'Reset usage')}</button>${error}</form></section>
        <section class="stack stack--wide"><h4>${icon('link')}${L('لینک اشتراک', 'Subscription link')}</h4>
          ${sub ? `<p class="note">${L('همهٔ سرورها رو یکجا به برنامه اضافه می‌کنه و حجم و روز باقی‌مونده رو نشون می‌ده.', 'Adds every server to the app at once and shows the data and days left.')}</p><div class="linkbox"><code dir="ltr">${esc(sub)}</code>${tool('copy', L('کپی لینک اشتراک', 'Copy subscription link'), `data-act="copy" data-text="${esc(sub)}"`)}${qr(`${p.id}/sub/sub`)}</div>${code(`${p.id}/sub/sub`, '')}` : `<p class="note">${L('برای لینک اشتراک باید دامنه داشته باشی. از بخش ', 'A subscription link needs a domain with SSL. Connect one in ')}<a href="#settings">${TITLES.settings()}</a>${L(' اضافه‌ش کن.', '.')}</p>`}</section>
        <section class="stack stack--wide detail-all"><div class="head"><h4>${icon('phone')}${L('دستگاه‌های وصل', 'Connected devices')}</h4><span class="small num">${n(used)}${p.limit ? L(' از ', ' of ') + n(p.limit) : ''}</span></div>
          ${p.devices.length ? `<ul class="devices">${p.devices.map(d => `<li>${ltr(d.ip)}<span class="small">${L('وصل به ', 'on ')}${where(d.from)}</span><span class="small num">${L('از ', 'for ')}${span(Date.now() / 1000 - d.since)}${L(' پیش', '')}</span>${d.ok ? mark(true, L('وصله', 'Connected')) : mark(false, L('بسته شد، بیشتر از سقفه', 'Blocked, over the limit'))}</li>`).join('')}</ul>` : `<p class="note">${L('الان هیچ دستگاهی وصل نیست.', 'No device is connected now.')}</p>`}
          <p class="small">${L('هر آی‌پی یه دستگاه حساب می‌شه. پس چند گوشی روی یه وای‌فای، یکی دیده می‌شن.', 'Each IP counts as one device, so phones on the same Wi-Fi count as one.')}</p></section>
        <section class="stack stack--wide detail-all"><div class="head"><h4>${icon('protocols')}${L('کانفیگ‌ها', 'Configs')}</h4>${p.groups.length > 1 ? `<div class="tabs" role="group" aria-label="${L('مسیر', 'Route')}">${p.groups.map(x => `<button type="button" data-act="pick" data-id="${p.id}" data-from="${esc(x.from)}" aria-pressed="${x === g}">${name(x)}</button>`).join('')}</div>` : ''}</div>
          ${g.links.length ? `<ul class="tiles">${g.links.map(l => { const id = `${p.id}/${g.from}/${l.key}`; return `<li class="tile"><span class="chip">${icon(l.key)}</span><div class="stack"><strong><bdi>${NAME[l.key]}</bdi></strong><span class="small">${ltr(data.ports[l.key].net.toUpperCase() + ' ' + data.ports[l.key].port)}</span></div>${tool('copy', L('کپی ', 'Copy ') + NAME[l.key], `data-act="copy" data-text="${esc(l.text)}"`)}${qr(id)}${code(id, NAME[l.key])}</li>`; }).join('')}</ul>` : ''}</section></div></td></tr>`;
    }).join('');
    const count = data.people.filter(p => sum(p.id).online).length;
    const DEVICE = { android: ['phone', L('اندروید', 'Android')], ios: ['phone', L('آیفون', 'iPhone')], windows: ['computer', L('ویندوز', 'Windows')], mac: ['computer', L('مک', 'Mac')] };
    return `<div class="head"><div class="stack"><h1>${TITLES.users()}</h1><p class="small num">${n(data.people.length)}${L(' کاربر، ', data.people.length === 1 ? ' user, ' : ' users, ')}${n(count)}${L(' نفر وصل', ' online')}</p></div><button class="btn ${adding ? '' : 'btn--primary'}" data-act="adding" aria-expanded="${adding}">${adding ? L('بستن', 'Close') : icon('plus') + L('کاربر جدید', 'New user')}</button></div>
      ${adding ? `<section class="card"><h2>${L('کاربر جدید', 'New user')}</h2><form class="form" data-form="people/add"><div class="field"><label for="name">${L('اسم', 'Name')}</label><input id="name" name="name" maxlength="40" required></div>${limitFields('', '', '')}${more('')}<button class="btn btn--primary">${L('ساختن کاربر', 'Create user')}</button>${error}</form><p class="note">${L('هر کدوم رو خالی بذاری، نامحدود می‌شه.', 'Leave any of them empty for no limit.')}</p></section>` : ''}
      ${rows ? `<section class="card card--table"><table class="users"><thead><tr><th scope="col">${L('کاربر', 'User')}</th><th scope="col">${L('حجم', 'Data')}</th><th scope="col">${L('زمان', 'Time')}</th><th scope="col">${L('فعال', 'Active')}</th><th scope="col"><span class="hide">${L('کارها', 'Actions')}</span></th></tr></thead><tbody>${rows}</tbody></table></section>` : `<section class="card"><p class="note">${L('هنوز کاربری نداری. با دکمهٔ «کاربر جدید» اولیش رو بساز.', 'No users yet. Create the first one with “New user”.')}</p></section>`}
      <section class="card"><div class="stack"><h2>${L('با چه برنامه‌هایی کار می‌کنه؟', 'Compatible apps')}</h2><p class="note">${L('دانلود مستقیم آخرین نسخهٔ پایدار، که خودکار از صفحهٔ رسمی هر برنامه خونده می‌شه. همینا توی صفحهٔ کاربر هم هست.', 'Direct downloads of the newest stable version, read automatically from each official page. The user page has them too.')}</p></div>
        <dl class="apps">${Object.entries(data.apps).map(([d, list]) => `<div><dt>${icon(DEVICE[d][0])}${DEVICE[d][1]}</dt><dd>${list.map(a => `<div class="app"><img class="app-icon" src="/assets/${esc(a.icon)}.png" width="40" height="40" alt="" loading="lazy"><div class="stack"><strong><bdi>${esc(a.name)}</bdi></strong>${a.version ? `<span class="small">${L('نسخهٔ ', 'Version ')}${ltr(a.version)}</span>` : ''}</div>${a.links.map(([label, url]) => `<a class="ibtn${label ? ' ibtn--text' : ''}" href="${esc(url)}" rel="noreferrer" title="${L('دانلود ', 'Download ')}${esc(a.name)} ${esc(label)}" aria-label="${L('دانلود ', 'Download ')}${esc(a.name)} ${esc(label)}">${icon('download')}${label ? `<bdi>${esc(label)}</bdi>` : ''}</a>`).join('')}</div>`).join('')}</dd></div>`).join('')}</dl></section>`;
  },
  tunnel() {
    const ir = iran(), me = data.servers.find(s => s.id === data.me);
    if (me.single) return `<section class="card"><div class="stack"><h2>${L('این سرور تنها کار می‌کنه', 'This server works alone')}</h2><p class="note">${L('تانل خاموشه و کاربرها مستقیم وصل می‌شن. اگه سرور ایران گرفتی، تانل رو روشن کن تا توکن نصبش رو بگیری.', 'The tunnel is off and users connect directly. When you get an Iran server, turn the tunnel on to get its install token.')}</p></div><div class="actions"><button class="btn" data-act="open-tunnel">${L('روشن کردن تانل', 'Turn the tunnel on')}</button></div></section>`;
    const tokenCard = me.role === 'foreign' ? `<section class="card"><div class="stack"><h2>${ir ? L('توکن سرور خارج', 'Foreign server token') : L('اضافه کردن سرور ایران', 'Connect an Iran server')}</h2><p class="note">${L('موقع نصب روی سرور ایران همین توکن رو وارد کن، بقیه‌ش خودکاره. توکن مثل رمزه، به کسی نده.', 'Paste this token when installing on the Iran server. The rest is automatic. The token is a secret, share it with nobody.')}</p></div>
      ${token ? `<code class="code">${esc(token)}</code><div class="actions"><button class="btn btn--primary" data-act="copy" data-text="${esc(token)}">${L('کپی توکن', 'Copy token')}</button></div>` : `<div class="actions"><button class="btn${ir ? '' : ' btn--primary'}" data-act="token">${L('نمایش توکن', 'Show token')}</button></div>`}</section>` : '';
    if (!ir) return tokenCard;
    if (!known(ir) || !ir.online) return `<section class="card"><h2>${L('سرور ایران', 'Iran server')}</h2>${away(ir)}<p class="note">${L('پنلش رو با آی‌پی خودش باز کن. اگه دیگه سرور ایران نداری، از اینجا حذفش کن.', 'Open its own panel by its IP. If you no longer use the Iran server, remove it here.')}</p>
      <div class="actions">${me.role === 'foreign' ? (confirming.has('iran') ? `<button class="btn" data-act="forget">${L('آره، حذف کن', 'Yes, remove')}</button><button class="btn btn--quiet" data-act="keep" data-id="iran">${L('نه', 'No')}</button>` : `<button class="btn" data-act="ask" data-id="iran">${L('حذف سرور ایران', 'Remove the Iran server')}</button>`) : ''}</div></section>${tokenCard}`;
    const t = ir.tunnel, off = t.exit === 'direct', used = best(t), many = t.servers.length > 1;
    const row = (tag, a, b, c, on) => `<button type="button" class="path" data-act="use" data-path="${esc(tag)}" aria-pressed="${on}"><span class="stack"><strong>${a}</strong><span class="small">${b}</span></span><span>${c}</span></button>`;
    return `<section class="card"><div class="stack"><h2>${L('سرور ایران از کجا به اینترنت وصل بشه؟', 'How the Iran server reaches the internet')}</h2><p class="note">${off ? L('الان با اینترنت ایران کار می‌کنه و سایت‌های فیلتر باز نمی‌شن.', 'It now uses Iranian internet, so filtering stays.') : L('الان از سرور خارج رد می‌شه. سایت‌های ایرانی مستقیم باز می‌شن.', 'Traffic leaves through the foreign server. Iranian sites open directly.')}</p></div>
        <div class="seg" role="group"><button type="button" data-act="exit" data-exit="tunnel" aria-pressed="${!off}">${L('تانل', 'Tunnel')}</button><button type="button" data-act="exit" data-exit="direct" aria-pressed="${off}">${L('مستقیم', 'Direct')}</button></div></section>
      ${t.servers.length && !off ? `<section class="card"><div class="head"><div class="stack"><h2>${L('مسیرهای تانل', 'Tunnel paths')}</h2><p class="note">${t.mode === 'auto' ? L('سریع‌ترین مسیری که کار می‌کنه خودکار انتخاب می‌شه.', 'The fastest healthy path is chosen automatically.') : L('روی یه مسیر ثابته. اگه قطع بشه خودش عوض نمی‌شه.', 'Locked to one path. It will not change if that path fails.')}</p></div>${testButton()}</div>
        <div class="paths">${row('auto', L('خودکار', 'Automatic'), used && t.mode === 'auto' ? L('الان روی ', 'Now on ') + method(used.method) : L('پیشنهادی', 'Recommended'), '', t.mode === 'auto')}${t.paths.map(p => row(p.tag, method(p.method) + (many ? ` <bdi>${esc(p.server)}</bdi>` : ''), (PATH[p.method] || (() => ''))(), p.ms === null ? `<span class="bad">${L('قطع', 'Down')}</span>` : ms(p.ms), t.mode === p.tag)).join('')}</div></section>` : ''}
      <section class="card"><div class="stack"><h2>${L('سرورهای خارج', 'Foreign servers')}</h2><p class="note">${L('اگه آی‌پی یکی فیلتر شد، یه سرور دیگه با توکنش اضافه کن. اتصال خودکار می‌ره روی اون.', 'If one IP gets blocked, add a second server by its token and traffic moves to it.')}</p></div>
        ${t.servers.length ? `<ul class="rows">${t.servers.map(s => `<li><div class="row row--wrap"><div class="stack"><h3><bdi>${esc(s.name)}</bdi></h3><p class="small">${ltr(s.ip)}</p></div><div class="actions">${confirming.has('s:' + s.name) ? `<span>${L('حذف بشه؟', 'Remove?')}</span><button class="btn" data-act="server-remove" data-name="${esc(s.name)}">${L('آره', 'Yes')}</button><button class="btn btn--quiet" data-act="keep" data-id="s:${esc(s.name)}">${L('نه', 'No')}</button>` : `<button class="btn btn--quiet" data-act="ask" data-id="s:${esc(s.name)}">${L('برداشتن', 'Remove')}</button>`}</div></div></li>`).join('')}</ul>` : ''}
        <form class="form" data-form="tunnel/add" data-server="iran"><div class="field"><label for="token">${L('توکن سرور خارج', 'Foreign server token')}</label><input id="token" name="token" dir="ltr" required placeholder="AT1..." autocomplete="off"></div><button class="btn btn--primary">${L('اضافه کردن', 'Add')}</button>${error}</form></section>${tokenCard}`;
  },
  protocols() {
    const on = data.servers.filter(s => known(s) && s.online);
    const result = (s, k) => {
      const r = s.test.protocols.find(x => x.key === k && x.from === s.id);
      return !s.protocols[k].ready ? '' : !r ? `<span class="small">${L('هنوز تست نشده', 'Not tested')}</span>` : r.ms === null ? mark(false, L('وصل نشد', 'Failed')) : mark(true, ms(r.ms));
    };
    const cf = foreign().find(s => known(s) && s.online && s.cdn), ir = iran() && known(iran()) && iran().online ? iran() : null;
    return `<section class="card"><div class="head"><p class="note">${L('بهتره همه روشن باشن تا اگه یکی فیلتر شد، بقیه کار کنن. توی تست، سرور مثل یه گوشی با هر پروتکل وصل می‌شه.', 'Keep them all on, so there is another way if one gets blocked. The test connects with each protocol like a phone would.')}</p>${testButton()}</div>
      <table class="matrix"><thead><tr><th scope="col">${L('پروتکل', 'Protocol')}</th><th scope="col">${L('پورت', 'Port')}</th>${on.map(s => `<th scope="col">${title(s)}</th>`).join('')}</tr></thead><tbody>${Object.entries(data.ports).map(([k, p]) => `<tr><th scope="row"><div class="who"><span class="chip">${icon(k)}</span><div class="stack"><bdi>${NAME[k]}</bdi><span class="small">${ABOUT[k]()}</span></div></div></th><td data-label="${L('پورت', 'Port')}">${ltr(p.net.toUpperCase() + ' ' + p.port)}</td>${on.map(s => `<td data-label="${s.role === 'iran' ? L('ایران', 'Iran') : L('خارج', 'Foreign')}"><div class="cell"><button class="switch" role="switch" aria-checked="${s.protocols[k].on && (k !== 'ws' || s.protocols[k].ready)}" aria-label="${NAME[k]}" data-act="protocol" data-server="${esc(s.id)}" data-key="${k}"${k === 'ws' && !s.domain ? ' disabled' : ''}></button>${k === 'ws' && !s.domain ? `<a href="#settings">${L('دامنه می‌خواد', 'Needs a domain')}</a>` : result(s, k)}</div></td>`).join('')}</tr>`).join('')}</tbody></table></section>
      <section class="card"><div class="stack"><h2>${L('سایت پوششی Reality', 'Reality disguise site')}</h2><p class="note">${L('Reality خودش رو جای این سایت جا می‌زنه. اگه از کار افتاد، یه سایت معروف دیگه که توی ایران بازه بنویس. لینک‌ها عوض می‌شن و لینک اشتراک خودش به‌روز می‌شه.', 'If Reality gets blocked, enter another well-known site that opens in Iran. It is checked before saving, and links change.')}</p></div>
        ${on.map(s => `<form class="form" data-form="sni" data-server="${esc(s.id)}"><div class="field"><label for="sni-${esc(s.id)}">${title(s)}</label><input id="sni-${esc(s.id)}" name="sni" dir="ltr" required value="${esc(s.sni)}"></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form>`).join('')}</section>
      ${cf ? `<section class="card"><div class="stack"><h2>${L('آی‌پی تمیز کلودفلر', 'Clean Cloudflare IP')}</h2><p class="note">${L('اگه کلودفلر کند شد، یه آی‌پی سریع‌تر پیدا کن. جستجو از داخل ایران انجام می‌شه و لینک WebSocket با همون وصل می‌شه.', 'The WebSocket link of the foreign server connects through this address. The search runs inside the Iran server.')}</p></div>
        <form class="form" data-form="clean" data-server="${esc(cf.id)}"><div class="field"><label for="clean">${L('آی‌پی', 'IP')}</label><input id="clean" name="clean" dir="ltr" placeholder="104.16.0.1" value="${esc(cf.clean)}"></div><button class="btn btn--primary">${L('ذخیره', 'Save')}</button>${ir ? `<button type="button" class="btn" data-act="scan"${scanning ? ' disabled' : ''}>${scanning ? L('در حال جستجو', 'Searching') : L('پیدا کردن آی‌پی سریع', 'Find the fastest')}</button>` : ''}${error}</form>
        ${ir && ir.scan.at ? (ir.scan.ips.length ? `<ul class="configs">${ir.scan.ips.map(x => `<li class="config">${ltr(x.ip)}<div class="actions">${ms(x.ms)}<button class="btn" data-act="clean" data-server="${esc(cf.id)}" data-ip="${esc(x.ip)}">${L('استفاده', 'Use')}</button></div></li>`).join('')}</ul>` : `<p class="note">${L('هیچ آی‌پی‌ای جواب نداد. بعداً دوباره امتحان کن.', 'No address answered. Try again later.')}</p>`) : ''}</section>` : ''}`;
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
      showcase: () => L('یه سایت نمونه‌کارِ طراحی وب که همین الان آماده‌ست. روی دامنهٔ اصلیت بذارش تا هر کی بازش کرد یه سایت معمولی ببینه، نه پنل.', 'A finished web design portfolio. Put it on your main domain, so visitors see an ordinary website and not a panel.'),
      files: () => L('فایل‌های سایتت رو ZIP کن و بفرست. باید index.html داخلش باشه.', 'Zip your site files and send them. There must be an index.html inside.'),
      docker: () => L('اسم ایمیج رو بنویس. داکر خودش نصب می‌شه و سایت جدا از بقیه اجرا می‌شه.', 'Enter the image name. Docker is installed for you and the site runs on its own.'),
      port: () => L('برای برنامه‌ای که خودت از قبل روی سرور اجرا کردی.', 'For a program you already run on the server.'),
    };
    const home = ir || (me.single ? me : null), here = home && home.id === data.me;
    const root = home && home.domain.split('.').length > 2 ? home.domain.split('.').slice(1).join('.') : '';
    const siteForm = `<div class="seg seg--four" role="group" aria-label="${L('نوع سایت', 'Site type')}">${Object.keys(KIND).map(k => `<button type="button" data-act="kind" data-kind="${k}" aria-pressed="${k === siteKind}">${KIND[k]()}</button>`).join('')}</div><p class="note">${HELP[siteKind]()}</p>
      ${siteKind === 'files' && !here ? `<p class="note">${home ? `<a href="${esc(home.panel)}#settings" target="_blank" rel="noreferrer">${L('برای فرستادن فایل، پنل سرور ایران رو باز کن', 'To send a file, open the panel of the Iran server')}</a>` : ''}</p>` : `<form class="form" data-form="${siteKind === 'files' ? 'sites/upload' : 'sites/add'}" data-server="${home ? esc(home.id) : ''}"><div class="field"><label for="sd">${L('دامنهٔ سایت', 'Site domain')}</label><input id="sd" name="domain" dir="ltr" required placeholder="example.com" value="${siteKind === 'showcase' && !(home && home.sites.some(x => x.domain === root)) ? esc(root) : ''}"></div>
        ${siteKind === 'showcase' ? `<input type="hidden" name="kind" value="showcase"><div class="field"><label for="sn">${L('اسم سایت', 'Site name')}</label><input id="sn" name="name" maxlength="60" placeholder="${L('استودیو نمونه', 'Sample Studio')}"></div><div class="field"><label for="sc">${L('راه تماس (ایمیل، شماره یا @اینستاگرام)', 'Contact (email, phone or @instagram)')}</label><input id="sc" name="contact" dir="ltr" maxlength="60" placeholder="hello@example.com"></div>` : ''}
        ${siteKind === 'files' ? `<div class="field"><label for="sf">${L('فایل ZIP', 'ZIP file')}</label><input id="sf" name="file" type="file" accept=".zip" required></div>` : ''}
        ${siteKind === 'docker' ? `<input type="hidden" name="kind" value="docker"><div class="field"><label for="si">${L('اسم ایمیج', 'Image name')}</label><input id="si" name="image" dir="ltr" required placeholder="nginx:alpine"></div>` : ''}
        ${siteKind === 'docker' || siteKind === 'port' ? `<div class="field field--short"><label for="sp">${siteKind === 'docker' ? L('پورت داخل ایمیج', 'Port in the image') : L('پورت', 'Port')}</label><input id="sp" name="port" dir="ltr" inputmode="numeric" required placeholder="${siteKind === 'docker' ? 80 : 3001}"></div>` : ''}
        <button class="btn btn--primary">${L('ساختن سایت', 'Create site')}</button>${error}</form>`}`;
    const sites = home ? `<section class="card"><div class="stack"><h2>${L('سایت‌های من', 'My sites')}</h2><p class="note">${L('سایت‌هات روی ', 'Your sites run on ')}${home.single ? L('همین سرور', 'this server') : L('سرور ایران', 'the Iran server')}${L(' بالا می‌آن. اول دامنه رو به آی‌پی ', '. First point the domain to ')}${ltr(home.host)}${L(' وصل کن، بعد از اینجا بسازش. SSL هم خودکار فعال می‌شه.', ', then create the site here. SSL turns on by itself.')}</p></div>
      ${home.sites.length ? `<ul class="rows">${home.sites.map(x => `<li><div class="row row--wrap"><div class="stack"><h3><a href="https://${esc(x.domain)}" target="_blank" rel="noreferrer"><bdi>${esc(x.domain)}</bdi></a></h3><p class="small">${KIND[x.kind]()}${x.kind === 'docker' ? ' ' + ltr(x.image) : x.kind === 'port' ? ' ' + ltr(x.port) : ''}${L('، ', ', ')}${STATE[x.state]()}</p></div><div class="actions">${confirming.has('w:' + x.domain) ? `<span>${x.kind === 'files' || x.kind === 'showcase' ? L('سایت و فایل‌هاش حذف بشه؟', 'Delete the site and its files?') : L('حذف بشه؟', 'Delete?')}</span><button class="btn" data-act="site-delete" data-server="${esc(home.id)}" data-domain="${esc(x.domain)}">${L('آره، حذف کن', 'Yes, delete')}</button><button class="btn btn--quiet" data-act="keep" data-id="w:${esc(x.domain)}">${L('نه', 'No')}</button>` : `<button class="btn btn--quiet" data-act="ask" data-id="w:${esc(x.domain)}">${L('حذف', 'Delete')}</button>`}</div></div></li>`).join('')}</ul>` : ''}
      <h3>${L('سایت جدید', 'New site')}</h3>${siteForm}</section>` : '';
    const safety = `<section class="card"><div class="stack"><h2>${L('پشتیبان و گزارش سرور ', 'Backup and log of ')}${title(me)}</h2><p class="note">${L('پشتیبان شامل کاربرها، کلیدها و تنظیماته، ولی فایل سایت‌ها توش نیست. جای امنی نگهش دار. با برگردوندنش، تنظیمات فعلی جایگزین می‌شه.', 'The backup holds users, keys and settings, but not the files of your sites. Keep it somewhere safe. Restoring it replaces the current settings.')}</p></div>
      <div class="actions"><a class="btn" href="api/backup" download>${L('دانلود پشتیبان', 'Download backup')}</a><button class="btn btn--quiet" data-act="logs">${logs ? L('بستن گزارش', 'Close log') : L('گزارش سرور', 'Server log')}</button></div>
      <form class="form" data-form="restore"><div class="field"><label for="rf">${L('برگردوندن پشتیبان', 'Restore a backup')}</label><input id="rf" name="file" type="file" accept=".gz,.tgz" required></div><button class="btn">${L('برگردوندن', 'Restore')}</button>${error}</form>
      ${logs ? `<pre class="code code--log">${esc(logs)}</pre>` : ''}</section>`;
    return `<div class="pair">${data.servers.map(card).join('')}</div>${sites}
      <section class="card"><div class="stack"><h2>${L('ورود به پنل', 'Panel login')}</h2><p class="note">${data.servers.length > 1 ? L('برای همهٔ سرورها یکیه.', 'The same on every server.') : ''}</p></div><form class="form" data-form="password"><div class="field"><label for="u">${L('نام کاربری', 'Username')}</label><input id="u" name="user" dir="ltr" autocomplete="username" value="${esc(data.user)}" required></div><div class="field"><label for="old">${L('رمز فعلی', 'Current password')}</label><input id="old" name="old" type="password" dir="ltr" autocomplete="current-password" required></div><div class="field"><label for="new">${L('رمز جدید، حداقل ۱۰ کاراکتر', 'New password, 10 or more characters')}</label><input id="new" name="new" type="password" dir="ltr" autocomplete="new-password" minlength="10" required></div><button class="btn">${L('ذخیره', 'Save')}</button>${error}</form></section>${safety}`;
  },
};
view.addEventListener('input', () => { dirty = true; }); // half-filled forms survive the refresh
function draw() {
  dirty = false;
  const key = SCREENS[location.hash.slice(1)] ? location.hash.slice(1) : 'overview';
  $('#side').innerHTML = `${brand}<nav class="nav" aria-label="${L('بخش‌ها', 'Sections')}">${Object.keys(SCREENS).map(k => `<a href="#${k}"${k === key ? ' aria-current="page"' : ''}>${icon(k)}${TITLES[k]()}</a>`).join('')}</nav><div class="tools">${tools()}<button type="button" data-tool="logout">${icon('out')}<span>${L('خروج', 'Sign out')}</span></button></div>`;
  document.title = TITLES[key]() + ' | AlirewaPanel';
  if (failed) {
    view.innerHTML = `<section class="card"><h1>${L('پنل به سرور وصل نمی‌شه', 'The panel cannot reach the server')}</h1><p class="note">${esc(failed[lang])}</p><div class="actions"><button class="btn btn--primary" data-act="retry">${L('دوباره', 'Try again')}</button></div></section>`;
    return;
  }
  view.innerHTML = data ? (key === 'overview' || key === 'users' ? '' : `<h1>${TITLES[key]()}</h1>`) + SCREENS[key]() : '<div class="skeleton"></div>';
  decorate();
}
// Plain buttons get the icon of what they do.
const ACT_ICON = { copy: 'copy', test: 'refresh', reset: 'refresh', token: 'key', scan: 'search', logs: 'log', delete: 'trash', 'site-delete': 'trash', 'server-remove': 'trash', forget: 'trash', retry: 'refresh' };
const FORM_ICON = { 'people/add': 'plus', 'tunnel/add': 'plus', 'sites/add': 'plus', 'sites/upload': 'upload', restore: 'upload', domain: 'globe' };
function decorate() {
  view.querySelectorAll('.btn[data-act]').forEach(b => addIcon(b, b.dataset.act === 'service' ? (b.dataset.do === 'update' ? 'update' : 'refresh') : ACT_ICON[b.dataset.act]));
  view.querySelectorAll('.btn[data-act="ask"]').forEach(b => addIcon(b, 'trash'));
  view.querySelectorAll('a.btn[download]').forEach(b => addIcon(b, 'download'));
  view.querySelectorAll('form[data-form]').forEach(f => addIcon(f.querySelector('.btn:not([type="button"])'), FORM_ICON[f.dataset.form] || 'save'));
}

// ---------------------------------------------------------------- actions
async function act(path, body, button, done) {
  busy = true;
  if (button) button.disabled = true;
  try {
    data = await call(path, body);
    if (done) say(done);
    document.activeElement.blur();
    draw();
    return true;
  } catch (e) {
    if (button) button.disabled = false;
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
view.addEventListener('click', async e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const d = b.dataset, done = L('انجام شد', 'Done');
  switch (d.act) {
    case 'copy': return copyText(d.text);
    case 'retry': return refresh();
    case 'test': return testAll();
    case 'use': return act('tunnel/use', { server: 'iran', path: d.path }, b, done);
    case 'exit': return act('tunnel/exit', { server: 'iran', exit: d.exit }, b, done);
    case 'server-remove': return act('tunnel/remove', { server: 'iran', name: d.name }, b, done);
    case 'open-tunnel': return act('tunnel/open', {}, b, done);
    case 'forget': return act('tunnel/forget', {}, b, done);
    case 'toggle': return act('people/toggle', { id: d.id }, b);
    case 'reset': return act('people/edit', { id: d.id, reset: 1 }, b, done);
    case 'unfold': open.has(d.id) ? open.delete(d.id) : open.add(d.id); return draw();
    case 'qr': qrShown = qrShown === d.id ? '' : d.id; return draw();
    case 'ask': confirming.add(d.id); return draw();
    case 'keep': confirming.delete(d.id); return draw();
    case 'delete': return act('people/delete', { id: d.id }, b, done);
    case 'protocol': return act('protocol', { server: d.server, key: d.key }, b);
    case 'clean': return act('clean', { server: d.server, clean: d.ip }, b, done);
    case 'scan':
      scanning = true; draw();
      await act('scan', { server: 'iran' }, null);
      scanning = false; return draw();
    case 'site-delete': return act('sites/delete', { server: d.server, domain: d.domain }, b, done);
    case 'adding': adding = !adding; draw(); if (adding) $('#name').focus(); return;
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
});
document.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, body = Object.fromEntries(new FormData(f));
  if (f.id === 'login-form') {
    const err = f.querySelector('.error');
    err.hidden = true;
    try { await call('login', body); refresh(); } catch (x) { err.textContent = x.text[lang]; err.hidden = false; }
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
  if (ok && f.dataset.form === 'people/add') { adding = false; draw(); }
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-tool]');
  if (!b) return;
  const root = document.documentElement;
  if (b.dataset.tool === 'logout') { await call('logout', {}).catch(() => {}); return login(); }
  if (b.dataset.tool === 'theme') root.dataset.theme = localStorage.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  else {
    lang = localStorage.lang = lang === 'fa' ? 'en' : 'fa';
    root.lang = lang;
    root.dir = L('rtl', 'ltr');
  }
  $('#login').hidden ? draw() : login();
});
addEventListener('hashchange', () => { token = ''; draw(); scrollTo(0, 0); view.focus(); });
draw();
refresh();
setInterval(() => { if (data && !document.hidden && !testing && !scanning) refresh(); }, 5000);
