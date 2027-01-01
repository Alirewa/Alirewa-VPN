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

// Seen from the server: did this page load through the VPN?
fetch(location.pathname.replace(/\/$/, '') + '/me').then(r => r.json()).then(r => {
  const me = $('#me');
  me.textContent = r.vpn ? words.yes : words.no;
  me.classList.toggle('ok', r.vpn);
}).catch(() => {}).finally(() => $('#me').classList.remove('sk'));
