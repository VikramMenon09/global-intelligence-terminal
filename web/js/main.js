import { h, clear, $, $$, toast, isMobile } from './dom.js';
import { api, ApiError } from './api.js';
import { route, go, onRoute, start, filtersOf, FILTER_DEFAULTS } from './state.js';
import { age, utc, LABELS, LABEL_HELP, num } from './format.js';
import { createFilters } from './filters.js';
import { createList, eventParams } from './list.js';
import { createDetail } from './detail.js';
import { initMap, updateMap, setSelected } from './map.js';
import { renderSources, renderDocuments, renderCountry } from './views.js';
import { openSettings } from './settings.js';

const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
};

let ingest = null, health = null, settings = null, countries = [], offline = null;
let lastFilterKey = null, wasRunning = false, lastRun = null, pollTimer = null;

/* ---------------- theme ---------------- */
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  $('#btn-theme').setAttribute('aria-pressed', String(t === 'light'));
  $('#btn-theme').textContent = 'Theme: ' + t;
  $('#btn-theme').title = 'Switch to ' + (t === 'light' ? 'dark' : 'light') + ' theme';
  store.set('git-theme', t);
}
applyTheme(store.get('git-theme') === 'dark' ? 'dark' : 'light');
$('#btn-theme').addEventListener('click', () => applyTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light'));

/* ---------------- phone overflow menu ---------------- */
const menu = $('#tb-menu'), moreBtn = $('#btn-more');
function closeMenu() { if (menu.classList.contains('open')) { menu.classList.remove('open'); moreBtn.setAttribute('aria-expanded', 'false'); moreBtn.focus(); } }
moreBtn.addEventListener('click', () => { const o = menu.classList.toggle('open'); moreBtn.setAttribute('aria-expanded', String(o)); if (o) menu.querySelector('button').focus(); });
menu.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b && b.id !== 'btn-theme') menu.classList.remove('open'), moreBtn.setAttribute('aria-expanded', 'false'); });
document.addEventListener('click', (e) => { if (menu.classList.contains('open') && !e.target.closest('#tb-menu, #btn-more')) { menu.classList.remove('open'); moreBtn.setAttribute('aria-expanded', 'false'); } });

/* ---------------- clock ---------------- */
const clockEl = $('#clock');
const tick = () => { clockEl.textContent = new Date().toISOString().slice(11, 19) + ' UTC'; };
tick(); setInterval(tick, 1000);

/* ---------------- onboarding / help text ---------------- */
const DEFS = [
  ['Anomaly', 'A country and event class whose hourly volume or tone departs from its own recent baseline. Needs at least 24 hours of baseline.'],
  ['Cluster', 'Related documents from at least two distinct domains that share wording. Duplicates are not counted twice.'],
  ['Alert', 'An official notice: a strong earthquake, an orange or red disaster alert, or a WHO outbreak notice.'],
  ['Labels', 'live = fetched recently; cached = older than twice its refresh interval; historical = annual or monthly series; delayed = daily reference data; estimated = title derived from a URL slug.'],
];
const fillDefs = (dl) => dl.append(...DEFS.flatMap(([t, d]) => [h('dt', {}, t), h('dd', {}, d)]));
fillDefs($('#help-defs'));

const onbBox = h('div', { id: 'n-onb' });
const dynBox = h('div', { id: 'n-dyn' });
$('#notices').append(onbBox, dynBox);
function renderOnboarding() {
  clear(onbBox);
  if (store.get('git-onboarding-dismissed') === '1') return;
  const dl = h('dl', {}); fillDefs(dl);
  const det = h('details', { class: 'onb' }, h('summary', {}, h('span', { class: 'ntag' }, 'Guide'), h('strong', {}, 'How to read this screen'), h('span', { class: 'muted' }, ' Each row is something the system detected; its evidence is underneath.')), dl);
  det.open = !isMobile();
  onbBox.append(h('div', { class: 'notice', role: 'region', 'aria-label': 'Getting started' }, h('div', { class: 'nbody' }, det),
    h('button', { class: 'btn', type: 'button', onclick: () => { store.set('git-onboarding-dismissed', '1'); renderOnboarding(); } }, 'Dismiss')));
}

/* ---------------- notices: backfill, stale, offline ---------------- */
const isFailed = (i) => !!i && (i.last_ok === false || !!i.last_error);
function renderDynamic() {
  clear(dynBox);
  if (offline) {
    dynBox.append(h('div', { class: 'notice bad', role: 'alert' }, h('span', { class: 'ntag' }, 'Offline'), h('div', { class: 'nbody' }, h('strong', {}, 'Server unreachable. '), offline,
      ' Data on screen may be out of date.'), h('button', { class: 'btn', type: 'button', onclick: () => poll(true) }, 'Retry')));
  }
  if (ingest && isFailed(ingest)) {
    dynBox.append(h('div', { class: 'notice warn', role: 'status' }, h('span', { class: 'ntag' }, 'Stale'), h('div', { class: 'nbody' }, h('strong', {}, 'Stale data. '),
      `The last ingest failed${ingest.last_error ? ': ' + ingest.last_error : ''}. Showing data from the last successful run${ingest.last_run ? ' (' + utc(ingest.last_run) + ')' : ''}.`)));
  } else if (ingest && !ingest.running && ingest.last_run && settings && Date.now() - Date.parse(ingest.last_run) > settings.refresh_minutes * 60000 * 3) {
    dynBox.append(h('div', { class: 'notice warn', role: 'status' }, h('span', { class: 'ntag' }, 'Stale'), h('div', { class: 'nbody' }, h('strong', {}, 'Stale data. '), `Last ingest ran ${age(ingest.last_run)} ago, more than three refresh intervals.`)));
  }
  const bh = health && health.baseline_hours;
  const backfilling = ingest && ingest.running && /backfill/i.test(ingest.phase || '');
  if (backfilling || (health && typeof bh === 'number' && bh < 24)) {
    const pct = ingest && ingest.running ? Math.round((ingest.progress || 0) * 100) : null;
    dynBox.append(h('div', { class: 'notice', role: 'status' }, h('span', { class: 'ntag' }, 'Baseline'), h('div', { class: 'nbody' },
      h('strong', {}, backfilling ? 'First backfill running. ' : 'Building baseline. '),
      'Anomaly detection needs at least 24 hours of baseline per country, so anomalies appear only after that.',
      typeof bh === 'number' ? ` Baseline so far: ${bh} of 24 hours.` : '', ingest && ingest.message ? ` ${ingest.message}.` : '', ' ',
      pct != null && h('progress', { max: 100, value: pct, 'aria-label': 'Backfill progress' }), pct != null && h('span', { class: 'mono' }, ` ${pct}%`))));
  }
}

/* ---------------- ingest status ---------------- */
function renderIngest() {
  const box = $('#ingest'); clear(box);
  if (offline && !ingest) { box.append(h('span', {}, h('span', { class: 'dot bad' }), 'offline')); return; }
  if (!ingest) { box.append(h('span', {}, 'status ...')); return; }
  const failed = isFailed(ingest);
  box.append(h('span', { class: 'phase', title: ingest.running ? 'Ingest running' : failed ? 'Last ingest failed' : 'Idle' }, h('span', { class: 'dot' + (ingest.running ? ' run' : failed || offline ? ' bad' : '') }), h('span', { class: 'phase-txt' }, ingest.running ? ingest.phase : failed ? 'failed' : 'idle')));
  if (ingest.running) box.append(h('progress', { max: 100, value: Math.round((ingest.progress || 0) * 100), 'aria-label': 'Ingest progress' }), h('span', { class: 'pct' }, Math.round((ingest.progress || 0) * 100) + '%'));
  else if (ingest.last_run) box.append(h('span', { class: 'lr', title: 'Last run ' + utc(ingest.last_run) }, 'last run ' + (age(ingest.last_run) === 'now' ? 'just now' : age(ingest.last_run) + ' ago')));
  $('#btn-refresh').disabled = !!ingest.running;
  $('#btn-refresh').textContent = ingest.running ? 'Running' : 'Refresh';
}

async function poll(manual) {
  clearTimeout(pollTimer);
  try {
    ingest = await api.get('/ingest/status');
    offline = null;
    const finished = (wasRunning && !ingest.running) || (lastRun && ingest.last_run && ingest.last_run !== lastRun && !ingest.running);
    wasRunning = !!ingest.running; lastRun = ingest.last_run || lastRun;
    if (finished || manual === true) { await refreshData(); }
  } catch (e) { offline = e.message; }
  renderIngest(); renderDynamic();
  pollTimer = setTimeout(poll, ingest && ingest.running ? 5000 : 60000);
}
async function refreshData() {
  try { health = await api.get('/health'); } catch { /* shown via offline notice */ }
  await loadCountries();
  lastFilterKey = null; // the next visit to Events reloads the list
  if (route.view === 'events') {
    lastFilterKey = JSON.stringify(filtersOf());
    await list.load(filtersOf(), { keepCount: true });
    detail.reload();
  } else {
    onRouteChange(route); // Sources, Documents and Country re-render with fresh data
  }
}

$('#btn-refresh').addEventListener('click', async (ev) => {
  const btn = ev.currentTarget; btn.disabled = true;
  try {
    await api.post('/ingest');
    toast('Ingest started. Progress shows in the top bar.');
    wasRunning = true; poll();
  } catch (e) {
    if (e.status === 429) toast(`Refresh not started: ${e.message}.${e.retryAfter ? ` Try again in ${e.retryAfter} s.` : ' Refreshes are limited to one per minute.'}`, true);
    else toast('Could not start ingest: ' + e.message, true);
    btn.disabled = !!(ingest && ingest.running);
  }
});

/* ---------------- components ---------------- */
const filtersUi = createFilters($('#filters'), {
  onChange: (patch) => { go({ params: { ...patch, id: '' } }, { push: !('min' in patch) }); closeDrawer(); },
  onClear: () => resetFilters(),
});
const detail = createDetail($('#detail'), {
  onBack: () => go({ params: { id: '' } }),
  onCountry: (iso) => go({ view: 'country', arg: iso, params: {} }, { replaceParams: true }),
});
const list = createList($('#list'), $('#list-count'), {
  onSelect: (id, o) => { go({ params: { id: String(id) } }); if (o && o.open && !isMobile()) setTimeout(() => $('#detail').focus({ preventScroll: true }), 0); },
  onClearFilters: () => resetFilters(),
  getIngest: () => ingest,
});
function resetFilters() { go({ params: Object.fromEntries([...Object.keys(FILTER_DEFAULTS), 'id'].map((k) => [k, ''])) }); closeDrawer(); }
$('#btn-filters-done').addEventListener('click', closeDrawer);

function pickCountry(iso) { go({ view: 'events', arg: '', params: { ...route.params, country: iso, id: '' } }, { replaceParams: true }); }

async function loadCountries() {
  try {
    countries = (await api.get('/countries')).items || [];
    filtersUi.setCountries(countries); filtersUi.set(filtersOf());
    updateMap(countries, filtersOf().country);
  } catch { /* the list and notices report connectivity */ }
}

/* ---------------- filter drawer and map toggle (phone) ---------------- */
function closeDrawer() {
  const f = $('#filters'); if (!f.classList.contains('open')) return;
  f.classList.remove('open'); $('#btn-filters').setAttribute('aria-expanded', 'false'); $('#btn-filters').focus();
}
$('#btn-filters').addEventListener('click', () => {
  const f = $('#filters'); const open = f.classList.toggle('open');
  $('#btn-filters').setAttribute('aria-expanded', String(open));
  if (open) f.querySelector('button, input, select').focus();
});
$('#btn-map-toggle').addEventListener('click', (e) => {
  const o = $('#map-panel').classList.toggle('mobile-open'); e.currentTarget.setAttribute('aria-expanded', String(o));
});

/* ---------------- phone detail overlay ---------------- */
// On phones the detail is a full-screen overlay above the list (so the list keeps its scroll position).
// Make what sits underneath inert so keyboard focus and screen readers cannot reach the hidden list.
const underDetail = ['#topbar', '#notices', '#left', '#map-panel'].map((q) => $(q));
function syncPhoneDetail(had, has) {
  const on = has && isMobile();
  underDetail.forEach((el) => { if (el) el.inert = on; });
  if (isMobile() && has && !had) $('#detail').focus({ preventScroll: true });
  if (isMobile() && had && !has) { const row = $('#left .row[aria-current="true"]'); if (row) row.focus({ preventScroll: true }); }
}
window.matchMedia('(max-width: 900px)').addEventListener('change', () => { const hd = document.body.classList.contains('has-detail'); syncPhoneDetail(hd, hd); });

/* ---------------- routing ---------------- */
const other = $('#view-other');
function onRouteChange(r) {
  $$('#nav a').forEach((a) => { if (a.dataset.view === (r.view === 'country' ? 'events' : r.view)) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  const evView = r.view === 'events';
  $('#view-events').hidden = !evView; other.hidden = evView;
  const bodyHasDetail = evView && !!r.params.id;
  const hadDetail = document.body.classList.contains('has-detail');
  document.body.classList.toggle('has-detail', bodyHasDetail);
  syncPhoneDetail(hadDetail, bodyHasDetail);
  if (!evView) document.title = `${r.view[0].toUpperCase() + r.view.slice(1)} - Global Intelligence Terminal`;
  else document.title = 'Events - Global Intelligence Terminal';
  if (r.view === 'sources') { renderSources(other); return; }
  if (r.view === 'documents') { renderDocuments(other, r.params.q || '', (q) => go({ params: { q } }, { push: false })); $('#search').value = r.params.q || ''; return; }
  if (r.view === 'country') { renderCountry(other, r.arg.toUpperCase(), { openEvent: (iso, id) => go({ view: 'events', arg: '', params: { country: iso, id: id ? String(id) : '' } }, { replaceParams: true }), back: () => go({ view: 'events', params: {} }, { replaceParams: true }) }); return; }

  const f = filtersOf(r);
  filtersUi.set(f);
  setSelected(f.country);
  $('#search').value = f.q;
  $('#exp-csv').href = api.href('/events/export', eventParams(f, { format: 'csv' }));
  $('#exp-json').href = api.href('/events/export', eventParams(f, { format: 'json' }));
  const key = JSON.stringify(f);
  const id = r.params.id ? Number(r.params.id) : null;
  list.setSelected(id);
  if (key !== lastFilterKey) {
    lastFilterKey = key;
    list.load(f).then((items) => {
      if (items && !route.params.id && !isMobile() && route.view === 'events' && items.length) go({ params: { id: String(items[0].id) } }, { push: false });
      else if (items && route.params.id) list.scrollTo(Number(route.params.id));
    });
  }
  detail.show(Number.isFinite(id) ? id : null);
  if (id) list.scrollTo(id);
}
onRoute(onRouteChange);

/* ---------------- search ---------------- */
const search = $('#search');
let searchTimer;
$('#search-form').addEventListener('submit', (e) => {
  e.preventDefault(); clearTimeout(searchTimer);
  const q = search.value.trim();
  if (route.view === 'documents') go({ params: { q } }, { push: false });
  else go({ view: 'events', arg: '', params: { ...(route.view === 'events' ? route.params : {}), q, id: '' } }, { replaceParams: true });
});
search.addEventListener('input', () => {
  clearTimeout(searchTimer);
  if (route.view === 'sources' || route.view === 'country') return;
  searchTimer = setTimeout(() => {
    const q = search.value.trim();
    if (route.view === 'documents') go({ params: { q } }, { push: false });
    else go({ params: { q, id: '' } }, { push: false });
  }, 350);
});

/* ---------------- dialogs and buttons ---------------- */
const dlgHelp = $('#dlg-help'), dlgSet = $('#dlg-settings');
$('#btn-help').addEventListener('click', () => dlgHelp.showModal());
$('#btn-settings').addEventListener('click', () => openSettings(dlgSet, (s) => { settings = s; renderDynamic(); }));
for (const d of [dlgHelp, dlgSet]) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });

/* ---------------- keyboard ---------------- */
let gPending = false, gTimer;
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  const typing = t instanceof HTMLElement && t.matches('input, textarea, select, [contenteditable="true"]');
  if (e.key === 'Escape') {
    if (document.querySelector('dialog[open]')) return; // native dialog closes itself
    if (menu.classList.contains('open')) { closeMenu(); return; }
    const mf = t instanceof HTMLElement && t.closest('details.more[open]');
    if (mf) { mf.open = false; mf.querySelector('summary').focus(); return; }
    if ($('#filters').classList.contains('open')) { closeDrawer(); return; }
    if (typing) t.blur();
    return;
  }
  if (typing || document.querySelector('dialog[open]')) return;
  if (gPending) {
    gPending = false; clearTimeout(gTimer);
    const v = { e: 'events', s: 'sources', d: 'documents' }[e.key];
    if (v) { e.preventDefault(); go({ view: v, arg: '', params: v === 'events' ? route.params : {} }, { replaceParams: true }); }
    return;
  }
  switch (e.key) {
    case '/': e.preventDefault(); search.focus(); search.select(); break;
    case '?': e.preventDefault(); dlgHelp.showModal(); break;
    case 'g': gPending = true; gTimer = setTimeout(() => { gPending = false; }, 1200); break;
    case 'j': case 'k': {
      if (route.view !== 'events') return;
      const ids = list.ids(); if (!ids.length) return;
      const cur = route.params.id ? ids.indexOf(Number(route.params.id)) : -1;
      const nx = e.key === 'j' ? Math.min(ids.length - 1, cur + 1) : Math.max(0, cur < 0 ? 0 : cur - 1);
      e.preventDefault();
      if (isMobile()) { const fo = document.activeElement.closest && document.activeElement.closest('.row'); const fi = fo ? ids.indexOf(Number(fo.dataset.id)) : -1; const n = e.key === 'j' ? Math.min(ids.length - 1, fi + 1) : Math.max(0, fi - 1); list.focusRow(ids[n]); }
      else { go({ params: { id: String(ids[nx]) } }, { push: false }); list.scrollTo(ids[nx]); }
      break;
    }
    case 'Enter': {
      if (route.view !== 'events' || t.closest('button, a, summary')) return;
      let id = route.params.id; if (!id && list.first() != null) id = String(list.first());
      if (id) { e.preventDefault(); go({ params: { id } }); if (!isMobile()) setTimeout(() => $('#detail').focus({ preventScroll: true }), 0); }
      break;
    }
    default:
  }
});

/* ---------------- boot ---------------- */
renderOnboarding();
(async function boot() {
  const mapReady = initMap($('#map-panel'), pickCountry);
  start(); // renders from the URL immediately: list loading skeleton while data arrives
  const [s, hl] = await Promise.allSettled([api.get('/settings'), api.get('/health')]);
  if (s.status === 'fulfilled') settings = s.value;
  if (hl.status === 'fulfilled') health = hl.value;
  await Promise.all([mapReady, loadCountries()]);
  renderDynamic();
  poll();
})();
