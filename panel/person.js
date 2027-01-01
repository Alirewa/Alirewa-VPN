'use strict';
const $ = s => document.querySelector(s), all = (s, f) => document.querySelectorAll(s).forEach(f);
const toast = $('#toast'), popup = $('#qr'), words = document.body.dataset;
let timer;
function say(text) {
  toast.textContent = text;
  if (toast.showPopover) { toast.hidePopover(); toast.showPopover(); } // above an open dialog too
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), 2500);
}
function device(name) {
  all('[data-device]', b => b.setAttribute('aria-pressed', b.dataset.device === name));
  all('[data-for]', s => { s.hidden = s.dataset.for !== name; });
}
function route(name) {
  all('[data-route]', b => b.setAttribute('aria-pressed', b.dataset.route === name));
  all('[data-from]', s => { s.hidden = s.dataset.from !== name; });
}
const ua = navigator.userAgent;
device(/iphone|ipad/i.test(ua) ? 'ios' : /windows/i.test(ua) ? 'windows' : /mac/i.test(ua) ? 'mac' : 'android');
const first = $('[data-route]');
if (first) route(first.dataset.route);

document.addEventListener('click', e => {
  if (e.target === popup) return popup.close(); // the dark area around it
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.device) device(d.device);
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
