'use strict';
const toast = document.getElementById('toast'), words = document.body.dataset;
let timer;
function say(text) {
  toast.textContent = text;
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), 2500);
}
function device(name) {
  document.querySelectorAll('[data-device]').forEach(b => b.setAttribute('aria-pressed', b.dataset.device === name));
  document.querySelectorAll('[data-for]').forEach(s => { s.hidden = s.dataset.for !== name; });
}
const ua = navigator.userAgent;
device(/iphone|ipad/i.test(ua) ? 'ios' : /windows/i.test(ua) ? 'windows' : /mac/i.test(ua) ? 'mac' : 'android');

document.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.device) device(d.device);
  if (d.copy) {
    (navigator.clipboard ? navigator.clipboard.writeText(d.copy) : Promise.reject())
      .then(() => say(words.copied), () => prompt(words.copythis, d.copy));
  }
  if (d.qr) {
    const img = b.closest('.config').querySelector('.qr');
    img.src = d.qr;
    img.hidden = !img.hidden;
    b.setAttribute('aria-expanded', !img.hidden);
  }
});

// Seen from the server: did this page load through the VPN?
fetch(location.pathname.replace(/\/$/, '') + '/me').then(r => r.json()).then(r => {
  const me = document.getElementById('me');
  me.textContent = r.vpn ? words.yes : words.no;
  me.hidden = false;
}).catch(() => {});
