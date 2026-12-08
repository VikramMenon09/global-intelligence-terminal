import { h, clear, isMobile } from './dom.js';
import { api, ApiError } from './api.js';
import { KIND_TAG, age, chip, countryLabel, int, keyNumber, num, sev, utc } from './format.js';

const PAGE = 50;
export const eventParams = (f, extra) => ({
  kind: f.kind === 'all' ? '' : f.kind, country: f.country, topic: f.topic, q: f.q,
  since_hours: f.since, min_score: f.min === '0' ? '' : f.min, sort: f.sort, ...extra,
});

export function createList(root, countEl, { onSelect, onClearFilters, getIngest }) {
  let items = [], total = 0, filters = null, selected = null, seq = 0, loading = false, error = null, loadingMore = false, moreError = null;

  const paramsOf = eventParams;
  const hasFilters = () => filters && (filters.kind !== 'all' || filters.country || filters.topic || filters.q || filters.min !== '0' || filters.since !== '24');

  async function load(f, { keepCount = false } = {}) {
    filters = f;
    const my = ++seq;
    loadingMore = false; // a new load supersedes any in-flight load-more
    const limit = keepCount ? Math.min(200, Math.max(PAGE, items.length)) : PAGE;
    if (!keepCount) { items = []; total = 0; }
    loading = !keepCount || !items.length; error = null; moreError = null; render();
    try {
      const r = await api.get('/events', paramsOf(f, { limit, offset: 0 }));
      if (my !== seq) return null;
      items = r.items || []; total = r.total ?? items.length;
    } catch (e) {
      if (my !== seq) return null;
      const msg = e instanceof ApiError ? e.message : String(e);
      if (keepCount && items.length) moreError = 'Could not refresh the list: ' + msg; else error = msg;
    }
    loading = false; render();
    return items;
  }
  async function more() {
    if (loadingMore || items.length >= total) return;
    loadingMore = true; moreError = null; render();
    const my = seq;
    try {
      const r = await api.get('/events', paramsOf(filters, { limit: PAGE, offset: items.length }));
      if (my !== seq) return;
      items = items.concat(r.items || []); total = r.total ?? total;
    } catch (e) {
      if (my === seq) moreError = 'Could not load more: ' + (e.message || e);
    } finally {
      if (my === seq) { loadingMore = false; render(); }
    }
  }

  function row(e) {
    const s = sev(e.score);
    const cs = countryLabel(e.countries);
    const btn = h('button', {
      class: 'row', type: 'button', 'data-id': e.id, 'aria-current': String(e.id === selected),
      onclick: () => onSelect(e.id, { open: true }),
    },
      h('span', { class: 'sc sev-' + s, title: 'Score ' + num(e.score) }, h('span', {}, num(e.score, 0)), h('small', {}, 'Score')),
      h('span', { class: 'rbody' },
        h('span', { class: 'rtitle', title: e.title }, h('span', { class: 'kind' }, KIND_TAG[e.kind] || String(e.kind).charAt(0).toUpperCase() + String(e.kind).slice(1)), e.title),
        h('span', { class: 'rmeta' }, h('span', { title: cs.title }, cs.text), h('span', { class: 'key', title: keyNumber(e) }, keyNumber(e)))),
      h('span', { class: 'rside' }, h('span', { title: 'Last seen ' + utc(e.last_seen) }, age(e.last_seen)), chip(e.data_label)));
    return h('li', {}, btn);
  }

  function render() {
    const keep = root.scrollTop;
    clear(root);
    countEl.textContent = loading ? 'loading' : error ? '' : `${int(items.length)} of ${int(total)}`;
    if (loading) {
      for (let i = 0; i < 8; i++) root.append(h('div', { class: 'skel', 'aria-hidden': 'true' }, h('i'), h('div', {}, h('i'), h('i', { style: 'width:60%' }))));
      root.append(h('span', { class: 'sr-only', role: 'status' }, 'Loading events'));
      return;
    }
    if (error) {
      root.append(h('div', { class: 'state err', role: 'alert' }, h('strong', {}, 'Could not load events'), error,
        h('div', {}, h('button', { class: 'btn', type: 'button', onclick: () => load(filters) }, 'Retry'))));
      return;
    }
    if (!items.length) {
      const ing = getIngest();
      const filling = !hasFilters() && ing && ing.running;
      root.append(h('div', { class: 'state' },
        h('strong', {}, filling ? 'Waiting for the first backfill' : hasFilters() ? 'No events match' : 'No events yet'),
        filling ? 'Events appear as the first backfill completes.' : hasFilters() ? 'Nothing in this window passes the current filters.' : 'Nothing has been detected in this window. Try a wider time window or run a refresh.',
        hasFilters() && h('div', {}, h('button', { class: 'btn', type: 'button', onclick: onClearFilters }, 'Clear filters'))));
      return;
    }
    const ul = h('ul', { class: 'rows', 'aria-label': 'Events' }, items.map(row));
    root.append(ul);
    if (moreError) root.append(h('div', { class: 'inline-err', role: 'alert' }, h('span', {}, moreError), h('button', { class: 'btn', type: 'button', onclick: () => (items.length < total ? more() : load(filters, { keepCount: true })) }, 'Retry')));
    if (items.length < total && !moreError) root.append(h('button', { class: 'btn load-more', type: 'button', disabled: loadingMore, onclick: more }, loadingMore ? 'Loading' : `Load more (${int(total - items.length)} left)`));
    root.scrollTop = keep;
  }

  return {
    load,
    setSelected(id) {
      selected = id;
      for (const b of root.querySelectorAll('.row')) b.setAttribute('aria-current', String(Number(b.dataset.id) === id));
    },
    ids: () => items.map((e) => e.id),
    first: () => (items[0] ? items[0].id : null),
    has: (id) => items.some((e) => e.id === id),
    scrollTo(id) {
      const b = root.querySelector(`.row[data-id="${id}"]`);
      if (!b) return;
      const box = root.getBoundingClientRect(), r = b.getBoundingClientRect();
      if (isMobile()) { if (r.top < 0 || r.bottom > window.innerHeight) window.scrollBy(0, r.top - 120); return; }
      if (r.top < box.top) root.scrollTop -= box.top - r.top;
      else if (r.bottom > box.bottom) root.scrollTop += r.bottom - box.bottom;
    },
    focusRow(id) { const b = root.querySelector(`.row[data-id="${id}"]`); if (b) b.focus(); },
    more,
  };
}
