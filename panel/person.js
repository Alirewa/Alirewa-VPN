'use strict';
const $ = s => document.querySelector(s), all = (s, f) => document.querySelectorAll(s).forEach(f);
const toast = $('#toast'), popup = $('#qr'), words = document.body.dataset;
let timer;
function say(text, link) {
  toast.textContent = text;
  toast.classList.toggle('bad', !!link);
  if (link) toast.append(Object.assign(document.createElement('a'), { href: link, rel: 'noreferrer', textContent: words.install }));
  if (toast.showPopover) { toast.hidePopover(); toast.showPopover(); } // above an open dialog too
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), link ? 8000 : 2500);
}
function route(name) {
  all('[data-route]', b => b.setAttribute('aria-pressed', b.dataset.route === name));
  all('[data-from]', s => { s.hidden = s.dataset.from !== name; });
}
const ua = navigator.userAgent;
const device = /iphone|ipad/i.test(ua) ? 'ios' : /windows/i.test(ua) ? 'windows' : /mac/i.test(ua) ? 'mac' : 'android', own = $(`[data-for="${device}"]`);
if ($('#ours')) $('#ours').hidden = device === 'ios' || device === 'mac'; // no version for these yet
all('[data-get]', a => { a.hidden = a.dataset.get !== device; });
if (own) own.parentNode.prepend(own); // the apps of this device come first
const first = $('[data-route]');
if (first) route(first.dataset.route);

// Hands a link to an app. A browser never says whether the app is there, but it loses the screen when one opens.
function hand(a) {
  let gone = false;
  const left = () => { gone = true; toast.classList.remove('on'); }, hidden = () => { if (document.hidden) left(); };
  addEventListener('blur', left); document.addEventListener('visibilitychange', hidden);
  if (/firefox|; wv\)/i.test(ua)) { // these show an error page for an unknown app, so let that happen out of sight
    const f = document.createElement('iframe');
    f.hidden = true; f.src = a.href; document.body.append(f); setTimeout(() => f.remove(), 4000);
  } else location.href = a.href;
  setTimeout(() => { if (!gone) say(words.missing.replace('{}', a.dataset.app), (a.parentNode.querySelector('[data-get]:not([hidden]), a[rel]') || a).href); }, 2000);
  setTimeout(() => { removeEventListener('blur', left); document.removeEventListener('visibilitychange', hidden); }, 9000);
}

document.addEventListener('click', e => {
  const app = e.target.closest('a[data-app]');
  if (app) { e.preventDefault(); return hand(app); }
  if (e.target === popup) return popup.close(); // the dark area around it
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.route) route(d.route);
  if (d.mode) mode(d.mode);
  if ('close' in d) popup.close();
  if (d.copy) {
    (navigator.clipboard ? navigator.clipboard.writeText(d.copy) : Promise.reject())
      .then(() => say(words.copied), () => prompt(words.copythis, d.copy));
  }
  if (d.qr) {
    $('#qr-title').textContent = d.name;
    const img = popup.querySelector('img');
    delete img.dataset.ready;
    img.src = d.qr;
    $('#qr-copy').dataset.copy = d.text;
    popup.showModal();
  }
});

document.addEventListener('load', e => { if (e.target.matches('img.qr')) e.target.dataset.ready = ''; }, true);
all('img.qr', x => { if (x.complete) x.dataset.ready = ''; });

// Seen from the server which devices of this account are connected. Asked again while the page is in front.
const hero = $('#hero'), pings = [];
async function look() {
  const at = performance.now();
  let r;
  try {
    const answer = await fetch(`${location.pathname.replace(/\/$/, '')}/me?lang=${document.documentElement.lang}`, { cache: 'no-store', signal: AbortSignal.timeout(8000) });
    if (!answer.ok) throw 0;
    r = await answer.json();
  } catch {
    if (document.hidden) return;
    hero.dataset.state = 'lost';
    $('#me strong').textContent = words.lost; $('#me .small').textContent = ''; $('#ping').textContent = '--- ms';
    return;
  }
  pings.push(performance.now() - at);
  if (pings.length > 5) pings.shift();
  $('#ping').textContent = Math.max(1, Math.round(Math.min(...pings))) + ' ms'; // the quickest of five: the rest is waiting, not distance
  hero.dataset.state = r.active ? r.vpn ? 'on' : 'off' : 'over';
  $('#me strong').textContent = !r.active ? words.ended : r.vpn ? words.yes : words.no;
  $('#me .small').textContent = !r.active ? '' : r.devices || (r.vpn ? words.here : words.open);
  for (const k of ['left', 'of', 'days', 'via', 'place']) $(`[data-live="${k}"]`).textContent = r[k];
  const flag = $('.fact .flag'), ring = $('.ring');
  if (flag && r.code && !flag.src.endsWith(`/${r.code}.svg`)) flag.src = `/assets/flags/${r.code}.svg`;
  if (ring) { ring.lastElementChild.setAttribute('stroke-dasharray', `${r.part} 100`); ring.classList.toggle('low', r.part <= 10); }
}
function mode(name) {
  all('[data-mode]', b => { const on = b.dataset.mode === name; b.setAttribute('aria-pressed', on); if (on) $('#mode').textContent = b.dataset.text; });
}
mode(device === 'android' || device === 'ios' ? 'tun' : 'system');
$('#check').addEventListener('click', async e => {
  const b = e.currentTarget;
  if (b.classList.contains('busy')) return;
  b.classList.add('busy'); pings.length = 0;
  await Promise.all([look(), new Promise(r => setTimeout(r, 600))]);
  b.classList.remove('busy');
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) { pings.length = 0; look(); } });
look().then(() => setTimeout(look, 600)); // the second one rides on an open connection and gives the true ping
setInterval(() => { if (!document.hidden) look(); }, 5000);
