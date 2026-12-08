import { h, clear } from './dom.js';
import { TOPICS } from './format.js';
import { FILTER_DEFAULTS } from './state.js';

const KINDS = [['all', 'All'], ['anomaly', 'Anomaly'], ['cluster', 'Cluster'], ['alert', 'Alert']];
const WINDOWS = [['6', '6h'], ['24', '24h'], ['72', '72h'], ['168', '7d']];

export function createFilters(root, { onChange, onClear }) {
  let countries = [];
  const els = {};

  function seg(name, label, opts, wide = true) {
    const wrap = h('div', { class: 'seg', role: 'radiogroup', 'aria-label': label });
    els[name] = wrap;
    for (const [v, t] of opts) {
      const b = h('button', { type: 'button', role: 'radio', 'aria-checked': 'false', 'data-v': v, onclick: () => onChange({ [name]: v }) }, t);
      wrap.append(b);
    }
    wrap.addEventListener('keydown', (e) => {
      if (!['ArrowRight', 'ArrowLeft'].includes(e.key)) return;
      const bs = [...wrap.querySelectorAll('button')];
      const i = bs.indexOf(document.activeElement);
      const n = bs[(i + (e.key === 'ArrowRight' ? 1 : bs.length - 1)) % bs.length];
      n.focus(); n.click(); e.preventDefault();
    });
    return h('div', { class: 'field' + (wide ? ' wide' : '') }, h('span', { class: 'lbl', id: 'lbl-' + name }, label), wrap);
  }

  els.topic = h('select', { id: 'f-topic', onchange: (e) => onChange({ topic: e.target.value }) },
    h('option', { value: '' }, 'All topics'), TOPICS.map((t) => h('option', { value: t }, t)));
  els.sort = h('select', { id: 'f-sort', onchange: (e) => onChange({ sort: e.target.value }) },
    h('option', { value: 'score' }, 'Score, high first'), h('option', { value: 'recent' }, 'Most recent'));
  els.country = h('input', { id: 'f-country', type: 'text', list: 'country-list', placeholder: 'Type a country or ISO3', autocomplete: 'off', spellcheck: 'false' });
  els.datalist = h('datalist', { id: 'country-list' });
  els.clearCountry = h('button', { class: 'btn', type: 'button', 'aria-label': 'Clear country filter', onclick: () => onChange({ country: '' }) }, 'Clear');
  els.minOut = h('output', { for: 'f-min', id: 'f-min-out' }, '0');
  let t;
  els.min = h('input', { id: 'f-min', type: 'range', min: '0', max: '100', step: '5', value: '0', 'aria-describedby': 'f-min-out' });
  els.min.addEventListener('input', () => { els.minOut.textContent = els.min.value; clearTimeout(t); t = setTimeout(() => onChange({ min: els.min.value }), 250); });
  els.country.addEventListener('change', () => {
    const v = els.country.value.trim();
    if (!v) return onChange({ country: '' });
    const hit = countries.find((c) => c.iso3.toLowerCase() === v.toLowerCase() || c.name.toLowerCase() === v.toLowerCase() || `${c.name} (${c.iso3})`.toLowerCase() === v.toLowerCase())
      || countries.filter((c) => c.name.toLowerCase().startsWith(v.toLowerCase()))[0];
    if (hit) onChange({ country: hit.iso3 });
    else { els.country.setCustomValidity('Unknown country'); els.country.reportValidity(); els.country.setCustomValidity(''); }
  });

  els.more = h('details', { class: 'more wide' },
    h('summary', {}, 'More filters', h('span', { class: 'mcount', id: 'more-count' })),
    h('div', { class: 'more-grid' },
      h('div', { class: 'field' }, h('label', { for: 'f-topic' }, 'Topic'), els.topic),
      h('div', { class: 'field' }, h('label', { for: 'f-min' }, 'Minimum score'), h('div', { class: 'range-row' }, els.min, els.minOut)),
      h('div', { class: 'field wide' }, h('label', { for: 'f-country' }, 'Country'), h('div', { class: 'country-row' }, els.country, els.clearCountry), els.datalist)));
  clear(root).append(
    seg('kind', 'Kind', KINDS),
    seg('since', 'Time window', WINDOWS, false),
    h('div', { class: 'field' }, h('label', { for: 'f-sort' }, 'Sort'), els.sort),
    els.more,
    h('div', { class: 'filter-foot' },
      h('button', { class: 'btn', type: 'button', onclick: onClear }, 'Reset filters'),
      h('button', { class: 'btn only-mobile primary', type: 'button', id: 'btn-filters-done' }, 'Show events')));

  return {
    setCountries(list) {
      countries = list.filter((c) => c.n_events > 0).sort((a, b) => a.name.localeCompare(b.name));
      clear(els.datalist).append(...countries.map((c) => h('option', { value: `${c.name} (${c.iso3})` })));
    },
    set(f) {
      for (const name of ['kind', 'since']) for (const b of els[name].querySelectorAll('button')) { const on = b.dataset.v === f[name]; b.setAttribute('aria-checked', String(on)); b.tabIndex = on ? 0 : -1; }
      els.topic.value = f.topic; els.sort.value = f.sort;
      els.min.value = f.min; els.minOut.textContent = f.min;
      const c = countries.find((x) => x.iso3 === f.country);
      els.country.value = f.country ? (c ? `${c.name} (${c.iso3})` : f.country) : '';
      els.clearCountry.hidden = !f.country;
      const n = [f.topic, f.country, f.min !== '0' ? f.min : ''].filter(Boolean).length;
      els.more.querySelector('#more-count').textContent = n ? ` (${n} active)` : '';
      if (n) els.more.open = true;
    },
  };
}
export const isDefault = (f) => Object.keys(FILTER_DEFAULTS).every((k) => (f[k] ?? '') === FILTER_DEFAULTS[k]);
