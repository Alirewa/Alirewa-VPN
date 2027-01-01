'use strict';
// Runs before the page paints, so the chosen theme and language never flash.
document.documentElement.dataset.theme = localStorage.theme || 'dark';
if (!document.documentElement.hasAttribute('data-fixed')) {
  const en = localStorage.lang !== 'fa'; // English unless Persian was chosen
  document.documentElement.lang = en ? 'en' : 'fa';
  document.documentElement.dir = en ? 'ltr' : 'rtl';
}
