// Route state lives in the URL hash: #/events?kind=anomaly&country=IRN&id=7 , #/sources , #/documents?q=x , #/country/IRN
export const VIEWS = ['events', 'sources', 'documents', 'country'];
export const FILTER_DEFAULTS = { kind: 'all', topic: '', country: '', since: '24', min: '0', sort: 'score', q: '' };

const listeners = new Set();
export const onRoute = (fn) => { listeners.add(fn); };

export function parseHash(hash = location.hash) {
  const raw = hash.replace(/^#\/?/, '');
  const [path, qs = ''] = raw.split('?');
  const parts = path.split('/');
  const view = VIEWS.includes(parts[0]) ? parts[0] : 'events';
  let arg = '';
  try { arg = parts[1] ? decodeURIComponent(parts[1]) : ''; } catch { arg = ''; }
  const params = Object.fromEntries(new URLSearchParams(qs));
  return { view, arg, params };
}
export function buildHash({ view, arg, params }) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v === '' || v == null) continue;
    if (view === 'events' && k in FILTER_DEFAULTS && FILTER_DEFAULTS[k] === String(v)) continue;
    p.set(k, v);
  }
  const qs = p.toString();
  return '#/' + view + (arg ? '/' + encodeURIComponent(arg) : '') + (qs ? '?' + qs : '');
}

export let route = parseHash();

export function filtersOf(r = route) { return { ...FILTER_DEFAULTS, ...pick(r.params, Object.keys(FILTER_DEFAULTS)) }; }
function pick(o, keys) { const out = {}; for (const k of keys) if (o[k] != null) out[k] = o[k]; return out; }

function emit() { for (const fn of listeners) fn(route); }

// patch: partial route; params are merged unless `replaceParams` is set.
export function go(patch, { push = true, replaceParams = false } = {}) {
  const next = {
    view: patch.view ?? route.view,
    arg: patch.arg ?? (patch.view && patch.view !== route.view ? '' : route.arg),
    params: replaceParams ? { ...(patch.params || {}) } : { ...route.params, ...(patch.params || {}) },
  };
  const hash = buildHash(next);
  if (hash === location.hash) { route = parseHash(hash); return; }
  history[push ? 'pushState' : 'replaceState'](null, '', hash);
  route = parseHash(hash);
  emit();
}
function sync() { const r = parseHash(); if (buildHash(r) !== buildHash(route)) { route = r; emit(); } }
window.addEventListener('popstate', sync);
window.addEventListener('hashchange', sync);
export function start() { route = parseHash(); emit(); }
