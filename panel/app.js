'use strict';
const $ = s => document.querySelector(s);
const view = $('#view'), toast = $('#toast');
let data = null, failed = '', timer, busy = false;
const open = new Set();      // people whose links are unfolded
const confirming = new Set(); // people waiting for a second tap on delete
let qrShown = '', token = '';

const NAME = { reality: 'Reality', ws: 'WebSocket', xhttp: 'XHTTP', hysteria: 'Hysteria2', wireguard: 'WireGuard', shadowsocks: 'Shadowsocks', reverse: 'معکوس' };
const ABOUT = {
  reality: 'انتخاب اول. ترافیکش شبیه یک سایت معمولی است.',
  ws: 'از دامنهٔ خودت رد می‌شود.',
  hysteria: 'برای خط ضعیف و پر از قطعی.',
  wireguard: 'ساده‌ترین راه برای آیفون و مک.',
  shadowsocks: 'سبک و سازگار با بیشتر برنامه‌ها.',
};
const nf = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 1 });
const plain = new Intl.NumberFormat('fa-IR', { useGrouping: false });
function size(b) {
  const u = ['بایت', 'کیلوبایت', 'مگابایت', 'گیگابایت', 'ترابایت'];
  let i = 0;
  while (b >= 1000 && i < 4) { b /= 1000; i++; }
  return nf.format(i < 2 ? Math.round(b) : b) + ' ' + u[i];
}
function ago(t) {
  if (!t) return 'هنوز وصل نشده';
  const m = Math.max(1, Math.round((Date.now() / 1000 - t) / 60));
  if (m < 60) return nf.format(m) + ' دقیقه پیش';
  if (m < 1440) return nf.format(Math.round(m / 60)) + ' ساعت پیش';
  return nf.format(Math.round(m / 1440)) + ' روز پیش';
}
const esc = s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
function say(text) {
  toast.textContent = text;
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), 3000);
}
function copyText(text) {
  const ok = () => say('کپی شد'), no = () => prompt('این متن را کپی کن', text);
  navigator.clipboard ? navigator.clipboard.writeText(text).then(ok, no) : no();
}

async function call(path, body) {
  const r = await fetch('api/' + path, body === undefined ? {} :
    { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Panel': '1' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) { login(); throw new Error(''); }
  if (!r.ok) throw new Error(j.error || 'سرور جواب نداد.');
  return j;
}
function login() {
  data = null;
  $('#app').hidden = true;
  $('#login').hidden = false;
  $('#pw').focus();
}
async function refresh() {
  if (busy) return;
  try {
    data = await call('state');
    failed = '';
  } catch (e) {
    if (!e.message) return;
    failed = e.message;
  }
  $('#login').hidden = true;
  $('#app').hidden = false;
  // never redraw under someone who is typing
  if (!view.contains(document.activeElement) || !document.activeElement.matches('input')) draw();
}

// ---------------------------------------------------------------- screens
function routeMap() {
  const t = data.tunnel, foreign = data.role === 'foreign';
  const stop = (a, b) => `<div class="stop"><strong>${a}</strong><span>${b}</span></div>`;
  const online = data.people.filter(p => p.online).length;
  const home = stop('خانه', online ? nf.format(online) + ' نفر وصل' : 'کسی وصل نیست');
  if (foreign) return `<div class="route route--short">${home}<div class="wire"></div>${stop('سرور خارج', `<bdi class="num">${esc(data.host)}</bdi>`)}<div class="wire"></div>${stop('اینترنت', 'مستقیم')}</div>`;
  const up = t.paths.filter(p => p.ms !== null);
  const best = up.length ? up.reduce((a, b) => a.ms <= b.ms ? a : b).tag : '';
  const used = t.mode === 'auto' ? best : t.mode;
  const many = new Set(t.paths.map(p => p.server)).size > 1;
  const lanes = t.paths.map(p => {
    const down = p.ms === null;
    return `<button type="button" class="lane${down ? ' lane--down' : ''}${p.tag === used ? ' lane--used' : ''}" data-act="use" data-path="${esc(p.tag)}" aria-pressed="${p.tag === used}">
      <span><bdi>${NAME[p.method] || esc(p.method)}${many ? ' ' + esc(p.server) : ''}</bdi><small class="num">${down ? 'قطع' : nf.format(p.ms) + ' میلی‌ثانیه'}</small></span></button>`;
  }).join('');
  if (t.exit === 'direct') return `<div class="route route--short">${home}<div class="wire"></div>${stop('ایران', `<bdi class="num">${esc(data.host)}</bdi>`)}<div class="wire"></div>${stop('اینترنت', 'داخل ایران')}</div>`;
  return `<div class="route">${home}<div class="wire"></div>${stop('ایران', `<bdi class="num">${esc(data.host)}</bdi>`)}
    <div class="lanes">${lanes || '<p class="note">در حال سنجیدن مسیرها</p>'}</div>
    ${stop('خارج', t.servers.map(s => `<bdi class="num">${esc(s.ip)}</bdi>`).join('<br>'))}<div class="wire${t.exit_ip ? '' : ' wire--off'}"></div>${stop('اینترنت', t.exit_ip ? 'وصل' : 'قطع')}</div>`;
}
const ICON = {
  yes: '<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d="M4 10.5l4 4 8-9" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  no: '<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
};
const mark = (ok, yes, no) => `<span class="mark${ok ? '' : ' mark--no'}">${ok ? ICON.yes : ICON.no}${ok ? yes : no}</span>`;
function siteTest() {
  const t = data.test;
  const head = `<div class="head"><h2>آزمایش فیلترینگ</h2><div class="actions"><button class="btn" data-act="self-test"${t.running ? ' disabled' : ''}>${t.running ? 'در حال آزمایش' : 'آزمایش دوباره'}</button></div></div>`;
  if (!t.at) return `<section>${head}<div class="empty"><p>اولین آزمایش یکی دو دقیقه بعد از روشن شدن پنل انجام می‌شود.</p></div></section>`;
  return `<section>${head}<p class="note">همین سرور مثل یک گوشی با وی‌پی‌ان وصل شد و این سایت‌ها را باز کرد. آخرین بار ${ago(t.at)}.</p>
    <table><thead><tr><th scope="col">سایت</th><th scope="col">بدون وی‌پی‌ان</th><th scope="col">با وی‌پی‌ان</th></tr></thead><tbody>
    ${t.sites.map(s => `<tr><th scope="row">${esc(s.name)}</th><td>${mark(s.direct, 'باز', 'بسته')}</td><td>${mark(s.vpn, 'باز', 'بسته')}</td></tr>`).join('')}</tbody></table></section>`;
}
function tested(key) {
  const r = data.test.protocols.filter(x => x.key === key);
  return r.length ? `<p class="tested">${r.map(x => mark(x.ms !== null, `${esc(x.title)} وصل شد، <span class="num">${nf.format(x.ms || 0)}</span> میلی‌ثانیه`, `${esc(x.title)} وصل نشد`)).join('')}</p>` : '';
}
const SCREENS = {
  route() {
    const t = data.tunnel, m = data.machine, iran = data.role === 'iran';
    const total = data.people.reduce((a, p) => a + p.up + p.down, 0);
    const auto = t.mode === 'auto';
    const direct = iran && t.exit === 'direct', linked = t.linked && t.linked.length;
    const title = !iran && t.linked ? (linked ? 'تانل با ایران برقرار است' : 'تانل با ایران برقرار نیست') : direct ? 'تانل خاموش است' : !iran ? 'سرور خارج آماده است' : !t.checked ? 'در حال سنجیدن مسیرها' : t.exit_ip ? 'اینترنت وصل است' : 'اینترنت قطع است';
    const note = direct ? 'ترافیک مستقیم از اینترنت ایران بیرون می‌رود و فیلترینگ برداشته نمی‌شود.' :
      !iran && t.linked ? (linked ? `سرور ایران از ${t.linked.map(k => '<bdi>' + NAME[k] + '</bdi>').join(' و ')} وصل است. خانواده مستقیم هم می‌تواند به این سرور وصل شود.` : 'سرور ایران الان وصل نیست. اگر هنوز نصبش نکرده‌ای، توکن را از تنظیمات بردار. اتصال مستقیم به این سرور جدا کار می‌کند.') : !iran ? 'خانواده می‌تواند مستقیم به این سرور وصل شود.' : auto ? 'سریع‌ترین مسیر سالم خودکار انتخاب می‌شود. برای قفل کردن روی یکی، آن را بزن.' : 'مسیر دستی انتخاب شده. اگر قطع شود، خودکار عوض نمی‌شود.';
    return `<section><div class="head"><h1>${title}</h1>${iran && !direct ? `<div class="actions">${auto ? '' : '<button class="btn btn--primary" data-act="use" data-path="auto">برگشت به خودکار</button>'}<button class="btn" data-act="test">سنجش دوباره</button></div>` : ''}</div>
      <p class="note">${note}</p>${routeMap()}
      ${iran && t.servers.length ? `<div class="seg seg--two" role="group" aria-label="خروجی اینترنت"><button type="button" data-act="exit" data-exit="tunnel" aria-selected="${!direct}">از تانل، بدون فیلتر</button><button type="button" data-act="exit" data-exit="direct" aria-selected="${direct}">مستقیم از ایران</button></div>` : ''}
      ${iran && !t.servers.length ? '<div class="empty"><h2>سرور خارج وصل نیست</h2><p>توکنش را در <a href="#settings">تنظیمات</a> اضافه کن تا سایت‌های فیلترشده باز شوند.</p></div>' : ''}</section>
      ${siteTest()}
      <section><h2>وضعیت سرور</h2><dl class="facts">
        ${iran && !direct ? `<div><dt>آی‌پی خروجی</dt><dd><bdi class="num">${esc(t.exit_ip || 'ندارد')}</bdi></dd></div>` : ''}
        <div><dt>مصرف همه</dt><dd class="num">${size(total)}</dd></div>
        ${m.ram === undefined ? '' : `<div><dt>رم پر شده</dt><dd class="num">${nf.format(m.ram)}٪</dd></div><div><dt>دیسک پر شده</dt><dd class="num">${nf.format(m.disk)}٪</dd></div><div><dt>روشن بوده</dt><dd class="num">${m.uptime > 86400 ? nf.format(Math.floor(m.uptime / 86400)) + ' روز' : nf.format(Math.max(1, Math.floor(m.uptime / 3600))) + ' ساعت'}</dd></div>`}
      </dl></section>`;
  },
  family() {
    const rows = data.people.map(p => {
      const un = open.has(p.id), del = confirming.has(p.id);
      const links = !un ? '' : p.groups.map(g => `<h4>${esc(g.title)}</h4><ul class="configs">${g.links.map(l => { const at = p.id + '/' + g.from + '/' + l.key; return `<li class="config"><div class="config-head"><h3><bdi>${NAME[l.key]}</bdi></h3><div class="actions">
        <button class="btn" data-act="copy" data-text="${esc(l.text)}">${l.key === 'wireguard' ? 'کپی تنظیم' : 'کپی لینک'}</button>
        <button class="btn btn--quiet" data-act="qr" data-id="${at}" aria-expanded="${qrShown === at}">کد QR</button></div></div>
        ${qrShown === at ? `<img class="qr" alt="کد QR برای ${NAME[l.key]}" src="api/qr/${at}.svg">` : ''}</li>`; }).join('')}</ul>`).join('');
      return `<li class="${p.on ? '' : 'off'}"><div class="row person-row"><button class="switch" role="switch" aria-checked="${p.on}" aria-label="اجازهٔ اتصال ${esc(p.name)}" data-act="toggle" data-id="${p.id}"></button>
        <div class="row-main"><h3><bdi>${esc(p.name)}</bdi></h3><p class="num">${!p.on ? 'خاموش' : p.online ? 'الان وصل است' : ago(p.seen)}، مصرف ${size(p.up + p.down)}</p></div>
        <div class="actions">${del ? `<span>حذف شود؟</span><button class="btn" data-act="delete" data-id="${p.id}">بله، حذف کن</button><button class="btn btn--quiet" data-act="keep" data-id="${p.id}">نه</button>` :
        `<button class="btn" data-act="copy" data-text="${esc(p.page)}"${p.on ? '' : ' disabled'}>کپی صفحهٔ شخصی</button><button class="btn btn--quiet" data-act="unfold" data-id="${p.id}" aria-expanded="${un}">لینک‌ها</button><button class="btn btn--quiet" data-act="ask" data-id="${p.id}">حذف</button>`}</div></div>${links}</li>`;
    }).join('');
    return `<section><h1>خانواده</h1><p class="note">برای هر نفر یک صفحهٔ شخصی ساخته می‌شود که راهنمای نصب و لینک‌ها داخلش است. فقط همان را برایش بفرست.${data.people.some(p => p.synced) ? ' نام‌هایی که از سرور ایران آمده‌اند را از همان پنل تغییر بده.' : ''}</p>
      <form class="form" data-form="people/add"><div class="field"><label for="name">نام</label><input id="name" name="name" maxlength="40" required placeholder="مثلاً مامان"></div><button class="btn btn--primary">اضافه کردن</button><p class="error" role="alert" hidden></p></form></section>
      ${rows ? `<ul class="rows">${rows}</ul>` : '<div class="empty"><h2>هنوز کسی نیست</h2><p>نام اولین نفر را بالا بنویس.</p></div>'}`;
  },
  protocols() {
    return `<section><h1>پروتکل‌ها</h1><p class="note">همه را روشن بگذار تا اگر یکی بسته شد، راه دیگری باشد. پورت هر کدام باید در فایروال سرور باز باشد.</p>
      <div class="actions"><button class="btn" data-act="self-test"${data.test.running ? ' disabled' : ''}>${data.test.running ? 'در حال آزمایش' : 'آزمایش همه'}</button></div></section>
      <ul class="rows">${data.protocols.map(p => `<li class="${p.ready ? '' : 'off'}"><div class="row"><button class="switch" role="switch" aria-checked="${p.on}" aria-label="${NAME[p.key]}" data-act="protocol" data-key="${p.key}"></button>
        <div class="row-main"><h3><bdi>${NAME[p.key]}</bdi></h3><p>${p.on && !p.ready && p.key === 'ws' ? 'اول در بخش دامنه یک دامنه وصل کن.' : ABOUT[p.key]}</p>${p.ready ? tested(p.key) : ''}</div>
        <bdi class="num" dir="ltr">${p.net.toUpperCase().replace('+', ' + ')} ${p.port}</bdi></div></li>`).join('')}</ul>`;
  },
  domain() {
    const d = data.domain, iran = data.role === 'iran';
    const cert = !d ? '' : data.cert ? 'گواهی معتبر فعال است.' : 'گواهی هنوز گرفته نشده. پورت ۸۰ را در فایروال باز بگذار و چند دقیقه صبر کن.';
    const sites = data.sites.map(s => `<li><div class="row"><div class="row-main"><h3><a href="https://${esc(s.domain)}" target="_blank" rel="noreferrer"><bdi>${esc(s.domain)}</bdi></a></h3><p>وصل به پورت <bdi class="num">${s.port}</bdi> روی همین سرور</p></div><button class="btn btn--quiet" data-act="site-delete" data-domain="${esc(s.domain)}">برداشتن</button></div></li>`).join('');
    return `<section><h1>دامنهٔ پنل</h1><p class="note">یک رکورد <bdi>A</bdi> با مقدار <bdi class="num">${esc(data.host)}</bdi> بساز، بعد نام دامنه را اینجا بنویس. گواهی <bdi>HTTPS</bdi> خودکار گرفته و تمدید می‌شود.</p>
      <form class="form" data-form="domain"><div class="field"><label for="domain">دامنه</label><input id="domain" name="domain" dir="ltr" placeholder="vpn.example.com" value="${esc(d)}"></div><button class="btn btn--primary">${d ? 'تغییر' : 'وصل کردن'}</button><p class="error" role="alert" hidden></p></form>
      ${d ? `<p>${cert}</p>` : ''}</section>
      ${iran ? `<section><h2>سایت‌ها روی همین سرور</h2><p class="note">سایتت را با داکر روی یک پورت داخلی بالا بیاور و دامنه‌اش را اینجا به همان پورت وصل کن.</p>
      <form class="form" data-form="sites/add"><div class="field"><label for="sd">دامنهٔ سایت</label><input id="sd" name="domain" dir="ltr" required placeholder="example.com"></div><div class="field"><label for="sp">پورت داخلی</label><input id="sp" name="port" dir="ltr" inputmode="numeric" required placeholder="3001"></div><button class="btn btn--primary">اضافه کردن</button><p class="error" role="alert" hidden></p></form>
      ${sites ? `<ul class="rows">${sites}</ul>` : '<div class="empty"><h3>هنوز سایتی نیست</h3><p>دو سایت نمونه در پوشهٔ <bdi>sites</bdi> ریپو آماده است.</p></div>'}</section>` : ''}`;
  },
  settings() {
    const iran = data.role === 'iran';
    const link = iran ? `<section><h1>سرور خارج تازه</h1><p class="note">توکنی را که نصب سرور خارج داده اینجا بگذار. اگر سرور فعلی مسدود شود، اتصال خودکار به سرور دیگر می‌رود.</p>
      <form class="form" data-form="tunnel/add"><div class="field"><label for="token">توکن</label><input id="token" name="token" dir="ltr" required placeholder="AT1..." autocomplete="off"></div><button class="btn btn--primary">اضافه کردن</button><p class="error" role="alert" hidden></p></form>
      ${data.tunnel.servers.length ? `<ul class="rows">${data.tunnel.servers.map(s => `<li><div class="row"><div class="row-main"><h3><bdi>${esc(s.name)}</bdi></h3><p><bdi class="num">${esc(s.ip)}</bdi></p></div>${confirming.has('s:' + s.name) ? `<span>برداشته شود؟</span><button class="btn" data-act="server-remove" data-name="${esc(s.name)}">بله</button><button class="btn btn--quiet" data-act="keep" data-id="s:${esc(s.name)}">نه</button>` : `<button class="btn btn--quiet" data-act="ask" data-id="s:${esc(s.name)}">برداشتن</button>`}</div></li>`).join('')}</ul>` : ''}</section>` :
      `<section><h1>وصل کردن سرور ایران</h1><p class="note">این توکن را هنگام نصب روی سرور ایران وارد کن. مثل رمز نگهش دار.</p>
      ${token ? `<code class="code">${esc(token)}</code><div class="actions"><button class="btn btn--primary" data-act="copy" data-text="${esc(token)}">کپی توکن</button></div>` : '<div class="actions"><button class="btn btn--primary" data-act="token">نمایش توکن</button></div>'}</section>
      <section><h2>آی‌پی سرور ایران</h2><p class="note">برای مسیر معکوس لازم است. بعد از تغییر، توکن تازه را به سرور ایران بده.</p>
      <form class="form" data-form="tunnel/iran-ip"><div class="field"><label for="ip">آی‌پی</label><input id="ip" name="ip" dir="ltr" required placeholder="1.2.3.4"></div><button class="btn">ذخیره</button><p class="error" role="alert" hidden></p></form></section>`;
    return `${link}<section><h2>رمز پنل</h2><form class="form" data-form="password"><div class="field"><label for="old">رمز فعلی</label><input id="old" name="old" type="password" dir="ltr" autocomplete="current-password" required></div><div class="field"><label for="new">رمز تازه، دست‌کم ۱۰ نویسه</label><input id="new" name="new" type="password" dir="ltr" autocomplete="new-password" minlength="10" required></div><button class="btn">تغییر رمز</button><p class="error" role="alert" hidden></p></form></section>
      <section><div class="actions"><button class="btn" data-act="logout">خروج از پنل</button></div></section>`;
  },
};
function draw() {
  const key = SCREENS[location.hash.slice(1)] ? location.hash.slice(1) : 'route';
  document.querySelectorAll('nav a').forEach(a => a.hash === '#' + key ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  if (failed) {
    view.innerHTML = `<div class="empty"><h1>پنل به سرور نرسید</h1><p>${esc(failed)}</p><div class="actions"><button class="btn btn--primary" data-act="retry">دوباره</button></div></div>`;
    return;
  }
  view.innerHTML = data ? SCREENS[key]() : '<div class="skeleton" aria-label="در حال گرفتن اطلاعات"></div>';
}

// ---------------------------------------------------------------- actions
async function act(path, body, button, done) {
  busy = true;
  if (button) button.disabled = true;
  try {
    data = await call(path, body);
    if (done) say(done);
    draw();
    return true;
  } catch (e) {
    if (button) button.disabled = false;
    if (e.message) {
      const slot = button && button.form && button.form.querySelector('.error');
      if (slot) { slot.textContent = e.message; slot.hidden = false; } else say(e.message);
    }
    return false;
  } finally {
    busy = false;
  }
}
view.addEventListener('click', async e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const d = b.dataset;
  switch (d.act) {
    case 'copy': return copyText(d.text);
    case 'retry': return refresh();
    case 'use': return act('tunnel/use', { path: d.path }, b, d.path === 'auto' ? 'حالت خودکار روشن شد' : 'مسیر قفل شد');
    case 'test': b.textContent = 'در حال سنجش'; return (await act('tunnel/test', {}, b)) || draw();
    case 'self-test': b.textContent = 'در حال آزمایش'; return (await act('test', {}, b, 'آزمایش تمام شد')) || draw();
    case 'exit': return act('tunnel/exit', { exit: d.exit }, b, d.exit === 'tunnel' ? 'تانل روشن شد' : 'مستقیم شد');
    case 'server-remove': return act('tunnel/remove', { name: d.name }, b, 'برداشته شد');
    case 'toggle': return act('people/toggle', { id: d.id }, b);
    case 'unfold': open.has(d.id) ? open.delete(d.id) : open.add(d.id); return draw();
    case 'qr': qrShown = qrShown === d.id ? '' : d.id; return draw();
    case 'ask': confirming.add(d.id); return draw();
    case 'keep': confirming.delete(d.id); return draw();
    case 'delete': return act('people/delete', { id: d.id }, b, 'حذف شد');
    case 'protocol': return act('protocol', { key: d.key }, b);
    case 'site-delete': return act('sites/delete', { domain: d.domain }, b, 'برداشته شد');
    case 'token':
      try { token = (await call('token')).token; draw(); } catch (err) { if (err.message) say(err.message); }
      return;
    case 'logout': await call('logout', {}).catch(() => {}); return login();
  }
});
view.addEventListener('submit', e => {
  e.preventDefault();
  const f = e.target;
  if (!f.dataset.form) return;
  token = '';
  act(f.dataset.form, Object.fromEntries(new FormData(f)), f.querySelector('button'), 'انجام شد');
});
$('#login-form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('#login .error');
  err.hidden = true;
  try {
    await call('login', { password: $('#pw').value });
    $('#pw').value = '';
    refresh();
  } catch (x) {
    err.textContent = x.message;
    err.hidden = false;
  }
});
addEventListener('hashchange', () => { draw(); view.focus(); });
draw();
refresh();
setInterval(() => { if (data && !document.hidden) refresh(); }, 15000);
