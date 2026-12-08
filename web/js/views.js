import { h, clear } from './dom.js';
import { api, ApiError } from './api.js';
import { QUAD_NAMES, age, chip, int, isNum, keyNumber, KIND_TAG, num, safeUrl, sev, utc } from './format.js';
import { indicatorTable } from './detail.js';
import { miniBars } from './charts.js';

function errBox(e, retry) {
  return h('div', { class: 'state err', role: 'alert' }, h('strong', {}, 'Could not load this view'), e instanceof ApiError ? e.message : String(e),
    h('div', {}, h('button', { class: 'btn', type: 'button', onclick: retry }, 'Retry')));
}
const loading = (t) => h('div', { class: 'state', role: 'status' }, t);

// ---------------- Sources ----------------
export async function renderSources(root) {
  clear(root).append(h('div', { class: 'view-head' }, h('h2', {}, 'Sources')), loading('Loading sources'));
  let r;
  try { r = await api.get('/sources'); } catch (e) { clear(root).append(h('div', { class: 'view-head' }, h('h2', {}, 'Sources')), errBox(e, () => renderSources(root))); return; }
  const items = r.items || [];
  let unmapped = null;
  try {
    const hl = await api.get('/health');
    const ent = Object.entries((hl && hl.unknown_fips) || {}).filter(([, n]) => Number.isFinite(n) && n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    if (ent.length) unmapped = `GDELT rows not counted: ${int(ent.reduce((t, [, n]) => t + n, 0))} with country codes that have no mapping (${ent.map(([k, n]) => `${k} ${int(n)}`).join(', ')}).`;
  } catch { /* health is optional here; show nothing */ }
  const rows = items.map((s) => {
    const keyed = s.needs_key && !s.key_present;
    const env = s.key_env;
    const unlocks = s.unlocks;
    const status = keyed ? 'needs_key' : s.status;
    return h('tr', {},
      h('td', {}, h('div', {}, s.homepage && safeUrl(s.homepage) ? h('a', { href: s.homepage, target: '_blank', rel: 'noopener noreferrer' }, s.name) : s.name), h('div', { class: 'muted mono id', style: 'font-size:11px' }, s.key)),
      h('td', {}, s.kind),
      h('td', {}, h('span', { class: 'status ' + status }, keyed ? 'needs key' : String(status).replace('_', ' ')),
        keyed && h('div', { class: 'keyhint' }, env ? ['Set ', h('code', { class: 'mono' }, env), ' to enable.'] : 'Needs an API key.', unlocks && ` Unlocks: ${unlocks}`),
        s.last_error && h('div', { class: 'muted', style: 'font-size:11.5px' }, 'Last error: ' + s.last_error)),
      h('td', { class: 'mono nw' }, s.last_fetch ? utc(s.last_fetch) : 'never'),
      h('td', { class: 'num' }, s.last_items == null ? '–' : int(s.last_items)),
      h('td', { class: 'lic' }, s.licence), h('td', {}, s.enabled ? 'on' : 'off'), h('td', {}, chip(s.data_label, true)));
  });
  clear(root).append(
    h('div', { class: 'view-head' }, h('h2', {}, 'Sources'), h('p', {}, `${items.length} configured. Source status comes from the fetch log.`)),
    h('div', { class: 'tbl-wrap', tabindex: '0', role: 'region', 'aria-label': 'Data sources table, scrolls sideways on narrow screens' }, h('table', { class: 'tbl tbl-stick' },
      h('caption', { class: 'sr-only' }, 'Data sources'),
      h('thead', {}, h('tr', {}, ['Source', 'Kind', 'Status', 'Last fetch (UTC)', 'Items', 'Licence', 'Enabled', 'Label'].map((t, i) => h('th', { class: i === 4 ? 'num' : '' }, t)))),
      h('tbody', {}, rows.length ? rows : h('tr', {}, h('td', { colspan: 8, class: 'muted' }, 'No sources reported.'))))),
    unmapped && h('p', { class: 'tbl-note' }, unmapped));
}

// ---------------- Documents ----------------
export function renderDocuments(root, q, setQ) {
  const PAGE = 50;
  let items = [], total = 0, err = null, busy = false, seq = 0;
  const input = h('input', { id: 'doc-q', type: 'search', placeholder: 'Search stored documents', value: q || '', 'aria-label': 'Search documents' });
  const out = h('div', {});
  const form = h('form', { class: 'docform', onsubmit: (e) => { e.preventDefault(); setQ(input.value.trim()); } }, input, h('button', { class: 'btn primary', type: 'submit' }, 'Search'));
  clear(root).append(h('div', { class: 'view-head' }, h('h2', {}, 'Documents'), h('p', {}, 'Every stored article and feed item, before clustering.')), form, out);

  async function load(more) {
    const my = ++seq; busy = true; err = null;
    if (!more) { items = []; draw(); }
    try {
      const r = await api.get('/documents', { q, limit: PAGE, offset: more ? items.length : 0 });
      if (my !== seq) return;
      items = more ? items.concat(r.items || []) : r.items || []; total = r.total ?? items.length;
    } catch (e) { if (my !== seq) return; err = e; }
    busy = false; draw();
  }
  function draw() {
    clear(out);
    if (busy && !items.length) { out.append(loading('Loading documents')); return; }
    if (err) { out.append(errBox(err, () => load(false))); return; }
    if (!items.length) { out.append(h('div', { class: 'state' }, h('strong', {}, q ? 'No documents match' : 'No documents yet'), q ? `Nothing matches "${q}".` : 'Run a refresh to ingest sources.',
      q ? h('div', {}, h('button', { class: 'btn', type: 'button', onclick: () => setQ('') }, 'Clear search')) : null)); return; }
    out.append(h('p', { class: 'muted mono' }, `${int(items.length)} of ${int(total)}`),
      h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
        h('caption', { class: 'sr-only' }, 'Documents'),
        h('thead', {}, h('tr', {}, ['Title', 'Domain', 'Source', 'Published (UTC)', 'Tone', 'Label'].map((t, i) => h('th', { class: i === 4 ? 'num' : '' }, t)))),
        h('tbody', {}, items.map((d) => {
          const u = safeUrl(d.url);
          return h('tr', {},
            h('td', {}, u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, d.title || d.url) : (d.title || '(untitled)'), d.title_derived && h('div', { class: 'muted', style: 'font-size:11px' }, 'title derived from URL')),
            h('td', { class: 'mono' }, d.domain), h('td', {}, d.source_name || d.source_key), h('td', { class: 'mono' }, utc(d.published_at)),
            h('td', { class: 'num' }, num(d.tone)), h('td', {}, chip(d.data_label)));
        })))));
    if (items.length < total) out.append(h('button', { class: 'btn load-more', type: 'button', onclick: () => load(true) }, `Load more (${int(total - items.length)} left)`));
  }
  load(false);
}

// ---------------- Country ----------------
export async function renderCountry(root, iso3, { openEvent, back }) {
  clear(root).append(loading('Loading country'));
  let c;
  try { c = await api.get('/countries/' + encodeURIComponent(iso3)); } catch (e) {
    clear(root).append(h('div', { class: 'view-head' }, h('h2', {}, iso3)), errBox(e, () => renderCountry(root, iso3, { openEvent, back }))); return;
  }
  const series = c.series || {};
  const evs = c.events || [];
  clear(root).append(
    h('div', { class: 'view-head' }, h('h2', {}, `${c.name} `, h('span', { class: 'muted mono' }, c.iso3)),
      h('button', { class: 'btn', type: 'button', onclick: () => openEvent(c.iso3) }, 'Filter events to this country'), h('button', { class: 'btn', type: 'button', onclick: back }, 'Back to events')),
    h('section', { class: 'sect' }, h('h3', {}, 'Articles per hour by event class, last 72 hours'),
      h('div', { class: 'country-grid' }, [1, 2, 3, 4].map((q) => {
        const s = series[String(q)] || [];
        return h('figure', { style: 'margin:0' }, h('figcaption', { class: 'chart-cap' }, `${QUAD_NAMES[q]} (class ${q})`),
          s.length ? h('div', { class: 'chart' }, miniBars(s, QUAD_NAMES[q])) : h('p', { class: 'muted' }, 'No series stored.'));
      }))),
    h('section', { class: 'sect' }, h('h3', {}, 'Recent events'),
      evs.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
        h('caption', { class: 'sr-only' }, 'Recent events for this country'),
        h('thead', {}, h('tr', {}, ['Score', 'Kind', 'Event', 'Key number', 'Age'].map((t, i) => h('th', { class: i === 0 ? 'num' : '' }, t)))),
        h('tbody', {}, evs.map((e) => h('tr', { class: 'clickable' },
          h('td', { class: 'num sev-' + sev(e.score) }, num(e.score, 0)), h('td', {}, h('span', { class: 'kind' }, KIND_TAG[e.kind] || e.kind)),
          h('td', {}, h('button', { class: 'linkbtn', type: 'button', onclick: () => openEvent(c.iso3, e.id) }, e.title)),
          h('td', { class: 'mono' }, keyNumber(e)), h('td', { class: 'mono' }, age(e.last_seen))))))) : h('p', { class: 'muted' }, 'No recent events for this country.')),
    h('section', { class: 'sect' }, h('h3', {}, 'Indicators'),
      (c.indicators || []).length ? indicatorTable(c.indicators) : h('p', { class: 'muted' }, 'No indicators stored for this country.')));
}
