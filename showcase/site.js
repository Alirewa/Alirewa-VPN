'use strict';
const fa = x => new Intl.NumberFormat('fa-IR').format(x);
const all = (s, root = document) => [...root.querySelectorAll(s)];
const MENU = [
  ['قهوهٔ دمی', 95, '<path d="M10 22h28v14a10 10 0 0 1-10 10h-8a10 10 0 0 1-10-10zM38 26h4a5 5 0 0 1 0 12h-4M18 8v6M26 8v6"/>'],
  ['چای و نبات', 60, '<path d="M14 14h28l-4 32H18zM15 22h26M28 14V6"/>'],
  ['کیک هل', 120, '<path d="M8 30l34-14v8L8 38zM8 38v8h34V24M8 42h34"/>'],
];
all('[data-cafe]').forEach(box => {
  const bag = MENU.map(() => 0);
  box.innerHTML = `<div class="demo-in"><div class="demo-top"><span>کافهٔ نمونه</span><span>منوی امروز</span></div><p class="demo-title">چی میل دارید؟</p>
    <ul class="menu">${MENU.map(([name, price, art], i) => `<li><svg viewBox="0 0 56 52" aria-hidden="true">${art}</svg><div><strong>${name}</strong><span>${fa(price)} هزار تومان</span></div><button class="add" type="button" data-i="${i}" aria-label="افزودن ${name}">افزودن</button></li>`).join('')}</ul>
    <div class="demo-sum" role="status"></div></div>`;
  const sum = box.querySelector('.demo-sum');
  const show = () => {
    const n = bag.reduce((a, b) => a + b, 0);
    sum.innerHTML = n ? `<span>${fa(n)} قلم در سفارش</span><strong>${fa(bag.reduce((a, b, i) => a + b * MENU[i][1], 0))} هزار تومان</strong>` : '<span>سفارش هنوز خالی است</span>';
  };
  box.addEventListener('click', e => { const b = e.target.closest('.add'); if (b) { bag[b.dataset.i]++; show(); } });
  show();
});
all('[data-design]').forEach(b => b.addEventListener('click', () => {
  all('[data-design]').forEach(x => x.setAttribute('aria-pressed', x === b));
  all('[data-cafe]').forEach(x => { x.dataset.demo = b.dataset.design; });
}));
const range = document.getElementById('w'), sized = document.querySelector('[data-sized]');
const resize = () => {
  sized.style.maxWidth = range.value + 'px';
  document.querySelector('output').textContent = fa(Math.round(sized.getBoundingClientRect().width)) + ' پیکسل';
};
range.addEventListener('input', resize);
addEventListener('resize', resize);
resize();

const TIMES = [['۱۶:۰۰', 1], ['۱۶:۲۰', 0], ['۱۶:۴۰', 1], ['۱۷:۰۰', 0], ['۱۷:۲۰', 1], ['۱۷:۴۰', 1], ['۱۸:۰۰', 0], ['۱۸:۲۰', 1]];
const choose = (box, items, done) => {
  box.innerHTML = items.map(([name, free], i) => `<button type="button" data-i="${i}" aria-pressed="false"${free ? '' : ' disabled'}>${name}</button>`).join('');
  box.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    all('button', box).forEach(x => x.setAttribute('aria-pressed', x === b));
    done(items[b.dataset.i]);
  });
};
choose(document.querySelector('[data-slots]'), TIMES, t => { document.querySelector('[data-slot-text]').textContent = `نوبت شما: شنبه ساعت ${t[0]}`; });
choose(document.querySelector('[data-glazes]'), [['سبز', 'oklch(45% 0.08 160)'], ['لاجوردی', 'oklch(42% 0.13 262)'], ['خاکی', 'oklch(62% 0.06 70)']], g => {
  document.querySelector('.glaze svg').style.setProperty('--glaze', g[1]);
  document.querySelector('[data-glaze-text]').textContent = 'لعاب ' + g[0];
});
