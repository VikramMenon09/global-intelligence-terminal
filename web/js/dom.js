// Tiny DOM helpers. Every API string reaches the page through text nodes or setAttribute, never innerHTML.
export function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  append(e, kids);
  return e;
}
export function append(e, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export function clear(n) { n.replaceChildren(); return n; }
export const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
export const isMobile = () => window.matchMedia('(max-width: 900px)').matches;

// Shared tooltip (hover and focus). Content is plain text.
let tipEl;
export function showTip(text, x, y) {
  tipEl = tipEl || document.getElementById('tip');
  tipEl.textContent = text; tipEl.hidden = false;
  const r = tipEl.getBoundingClientRect();
  const nx = Math.min(x + 14, window.innerWidth - r.width - 8);
  const ny = y + 18 + r.height > window.innerHeight ? y - r.height - 10 : y + 18;
  tipEl.style.left = Math.max(4, nx) + 'px'; tipEl.style.top = Math.max(4, ny) + 'px';
}
export function hideTip() { tipEl = tipEl || document.getElementById('tip'); tipEl.hidden = true; }
export function attachTip(el, text) {
  el.addEventListener('mousemove', (e) => showTip(text, e.clientX, e.clientY));
  el.addEventListener('mouseleave', hideTip);
  el.addEventListener('focus', () => { const r = el.getBoundingClientRect(); showTip(text, r.left, r.bottom - 14); });
  el.addEventListener('blur', hideTip);
}

let toastTimer;
export function toast(msg, bad = false) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.textContent = ''; }, 7000);
}
