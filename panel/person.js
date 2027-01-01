'use strict';
const toast = document.getElementById('toast');
let timer;
function say(text) {
  toast.textContent = text;
  toast.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('on'), 2500);
}
function copyText(text) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  return Promise.reject();
}
function device(name) {
  document.querySelectorAll('[data-device]').forEach(b => b.setAttribute('aria-selected', b.dataset.device === name));
  document.querySelectorAll('[data-for]').forEach(s => { s.hidden = s.dataset.for !== name; });
}
const ua = navigator.userAgent;
device(/android/i.test(ua) ? 'android' : /iphone|ipad/i.test(ua) ? 'ios' : /mac/i.test(ua) ? 'mac' : /windows/i.test(ua) ? 'windows' : 'android');

document.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.device) device(b.dataset.device);
  if (b.dataset.copy) copyText(b.dataset.copy).then(() => say('کپی شد'), () => prompt('این متن را کپی کن', b.dataset.copy));
  if (b.dataset.qr) {
    const img = b.closest('.config').querySelector('.qr');
    img.src = b.dataset.qr;
    img.hidden = !img.hidden;
    b.setAttribute('aria-expanded', !img.hidden);
  }
});

// Seen from the server: did this page load through the VPN?
fetch(location.pathname.replace(/\/$/, '') + '/me').then(r => r.json()).then(r => {
  const me = document.getElementById('me');
  me.textContent = r.vpn ? 'این دستگاه الان از وی‌پی‌ان رد می‌شود.' : 'این دستگاه الان به وی‌پی‌ان وصل نیست.';
  me.hidden = false;
}).catch(() => {});
