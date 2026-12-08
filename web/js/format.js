import { h } from './dom.js';

export const TOPICS = ['verbal-cooperation', 'material-cooperation', 'verbal-conflict', 'material-conflict', 'central-bank', 'disaster', 'health', 'general'];
export const KIND_TAG = { anomaly: 'Anomaly', cluster: 'Cluster', alert: 'Alert' };
export const LABELS = ['live', 'cached', 'historical', 'delayed', 'estimated'];
export const LABEL_HELP = {
  live: 'Source fetched within twice its refresh interval.',
  cached: 'Source data is older than twice its refresh interval.',
  historical: 'Annual or monthly series (World Bank, Treasury).',
  delayed: 'Daily reference data (ECB rates).',
  estimated: 'Title derived from the article URL, not read from the page.',
};
export const QUAD_NAMES = { 1: 'Verbal cooperation', 2: 'Material cooperation', 3: 'Verbal conflict', 4: 'Material conflict' };

export const isNum = (n) => typeof n === 'number' && Number.isFinite(n);
export const num = (n, d = 1) => (isNum(n) ? n.toFixed(d) : '–');
export const int = (n) => (isNum(n) ? Math.round(n).toLocaleString('en-US') : '–');

export function sev(score) { // 1..4
  if (!isNum(score)) return 0;
  return score >= 80 ? 4 : score >= 60 ? 3 : score >= 40 ? 2 : 1;
}
export function zsev(z) {
  const a = Math.abs(z);
  return !isNum(z) ? 0 : a >= 6 ? 4 : a >= 4.5 ? 3 : a >= 3.5 ? 2 : 1;
}

export function age(iso) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return '–';
  const m = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (m < 1) return 'now';
  if (m < 60) return m + 'm';
  if (m < 2880) return Math.round(m / 60) + 'h';
  return Math.round(m / 1440) + 'd';
}
export function utc(iso) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso ? String(iso) : '–';
  return new Date(t).toISOString().slice(0, 16).replace('T', ' ') + 'Z';
}
export function utcShort(iso) {
  const t = Date.parse(iso);
  return Number.isNaN(t) ? '–' : new Date(t).toISOString().slice(5, 16).replace('T', ' ');
}

export function safeUrl(u) { return typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null; }

export function chip(label, na = false) {
  if (!label) return na ? h('span', { class: 'chip lab-na', title: 'No data label: source has not run' }, 'n/a') : null;
  const known = LABELS.includes(label) ? label : 'cached';
  return h('span', { class: 'chip lab-' + known, title: LABEL_HELP[label] || label }, String(label));
}

export function keyNumber(e) {
  if (e.kind === 'anomaly' && e.observed != null) {
    let s = `${int(e.observed)} articles vs median ${num(e.baseline_median, e.baseline_median % 1 ? 1 : 0)}`;
    if (isNum(e.volume_z) && e.volume_z >= 0) s += `, z ${num(e.volume_z)}`;
    else if (isNum(e.tone_z)) s += `, tone z ${num(e.tone_z)}`;
    return s;
  }
  if (e.kind === 'anomaly' && isNum(e.tone_z)) return `tone z ${num(e.tone_z)}`;
  if (e.kind === 'cluster') return `${int(e.n_docs)} stored sources, ${int(e.n_domains)} domains`;
  return e.n_docs > 1 ? `${int(e.n_docs)} stored sources` : 'official source';
}

// First `max` country codes plus "+n"; full names go in the title.
export function countryLabel(countries, max = 2) {
  const cs = countries || [];
  if (!cs.length) return { text: 'no country', title: 'No country attributed' };
  const shown = cs.slice(0, max).map((c) => c.iso3).join(' ');
  return { text: cs.length > max ? `${shown} +${cs.length - max}` : shown, title: cs.map((c) => c.name).join(', ') };
}
