// World choropleth by max_score. Colour classes mirror the severity scale; countries without data stay neutral.
import { h, clear, showTip, hideTip } from './dom.js';
import { api } from './api.js';
import { sev, isNum, num } from './format.js';
const d3 = window.d3;
const topojson = window.topojson;

let svg, paths, byNum = new Map(), geo = null, onPick = () => {}, tableMode = false;
let body, panel, countries = [], selected = '', lastBox = [0, 0], resizeTimer = 0;

export async function initMap(panelEl, pick) {
  panel = panelEl; onPick = pick;
  clear(panel);
  const head = h('div', { class: 'map-head' },
    h('h2', {}, 'Max score by country'),
    h('div', { class: 'legend', 'aria-label': 'Legend' },
      h('span', {}, h('span', { class: 'sw', style: 'background:var(--nodata)' }), 'no data'),
      h('span', {}, h('span', { class: 'sw', style: 'background:var(--map-1)' }), '<40'),
      h('span', {}, h('span', { class: 'sw', style: 'background:var(--map-2)' }), '40-59'),
      h('span', {}, h('span', { class: 'sw', style: 'background:var(--map-3)' }), '60-79'),
      h('span', {}, h('span', { class: 'sw', style: 'background:var(--map-4)' }), '80+')),
    h('div', { class: 'map-actions' },
      h('button', { class: 'btn', type: 'button', id: 'btn-ctable', 'aria-pressed': 'false', onclick: toggleTable }, 'Country table'),
      h('button', { class: 'btn', type: 'button', id: 'btn-maphide', 'aria-expanded': 'true', onclick: toggleCollapse }, 'Hide')));
  body = h('div', { class: 'map-body' }, h('div', { class: 'map-loading' }, 'Loading map'));
  panel.append(head, body);
  try {
    const res = await fetch('vendor/countries-110m.json');
    const topo = await res.json();
    geo = topojson.feature(topo, topo.objects.countries).features.filter((f) => String(f.id).padStart(3, '0') !== '010');
  } catch {
    clear(body).append(h('div', { class: 'map-loading' }, 'Map data failed to load. Use the country table.'));
    return;
  }
  draw();
  new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (tableMode || !geo || body.hidden || !body.clientWidth) return;
      if (Math.floor(body.clientWidth) !== lastBox[0] || Math.floor(body.clientHeight) !== lastBox[1]) draw();
    }, 120);
  }).observe(body);
}

function toggleCollapse(e) {
  const hide = panel.classList.toggle('collapsed');
  body.hidden = hide;
  e.currentTarget.textContent = hide ? 'Show' : 'Hide';
  e.currentTarget.setAttribute('aria-expanded', String(!hide));
}
function toggleTable(e) {
  tableMode = !tableMode;
  e.currentTarget.setAttribute('aria-pressed', String(tableMode));
  draw();
}

function draw() {
  if (!body) return;
  clear(body);
  if (tableMode || !geo) { body.append(countryTable()); return; }
  // Fit to the rendered box (1 SVG unit = 1 CSS px) so nothing is clipped; draw() re-runs on resize.
  const W = Math.max(Math.floor(body.clientWidth), 120), H = Math.max(Math.floor(body.clientHeight), 80);
  lastBox = [W, H];
  const pad = 6;
  const proj = d3.geoNaturalEarth1().fitExtent([[pad, pad], [W - pad, H - pad]], { type: 'Sphere' });
  const path = d3.geoPath(proj);
  svg = d3.create('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img')
    .attr('aria-label', 'World map shaded by highest event score per country. Use the Country table button for the same data as text.');
  svg.append('path').attr('class', 'sphere').datum({ type: 'Sphere' }).attr('d', path);
  svg.append('path').attr('class', 'grat').datum(d3.geoGraticule10()).attr('d', path);
  byNum = new Map(countries.map((c) => [String(c.iso_num).padStart(3, '0'), c]));
  paths = svg.append('g').selectAll('path').data(geo).join('path').attr('d', path);
  paths.each(function (f) {
    const c = byNum.get(String(f.id).padStart(3, '0'));
    const has = c && c.n_events > 0 && isNum(c.max_score);
    d3.select(this).attr('class', 'ctry' + (has ? ' has s' + sev(c.max_score) : '') + (has && c.iso3 === selected ? ' sel' : ''));
  });
  paths.on('mousemove', (ev, f) => {
    const c = byNum.get(String(f.id).padStart(3, '0'));
    const name = (c && c.name) || (f.properties && f.properties.name) || 'Unknown';
    showTip(c && c.n_events > 0 ? `${name}\n${c.n_events} events, max score ${num(c.max_score)}, max volume z ${num(c.max_volume_z)}\nclick to filter` : `${name}\nno data`, ev.clientX, ev.clientY);
  }).on('mouseleave', hideTip).on('click', (ev, f) => {
    const c = byNum.get(String(f.id).padStart(3, '0'));
    if (c && c.n_events > 0) { hideTip(); onPick(c.iso3 === selected ? '' : c.iso3); }
  });
  body.append(svg.node());
}

function countryTable() {
  const rows = [...countries].filter((c) => c.n_events > 0).sort((a, b) => (b.max_score ?? -1) - (a.max_score ?? -1));
  const t = h('table', { class: 'tbl' },
    h('caption', { class: 'sr-only' }, 'Countries with events, highest score first. Select a country to filter the event list.'),
    h('thead', {}, h('tr', {}, h('th', {}, 'Country'), h('th', { class: 'num' }, 'Events'), h('th', { class: 'num' }, 'Max score'), h('th', { class: 'num' }, 'Max vol z'))),
    h('tbody', {}, rows.length ? rows.map((c) => h('tr', {},
      h('td', {}, h('button', { class: 'linkbtn', type: 'button', 'aria-pressed': String(c.iso3 === selected), onclick: () => onPick(c.iso3 === selected ? '' : c.iso3) }, `${c.name} (${c.iso3})`)),
      h('td', { class: 'num' }, c.n_events),
      h('td', { class: 'num sev-' + sev(c.max_score) }, num(c.max_score)),
      h('td', { class: 'num' }, num(c.max_volume_z)))) : h('tr', {}, h('td', { colspan: 4, class: 'muted' }, 'No country has events yet.'))));
  return h('div', { class: 'ctable-wrap' }, t);
}

export function updateMap(list, sel) {
  countries = list || []; selected = sel || '';
  draw();
}
export function setSelected(sel) {
  selected = sel || '';
  if (!tableMode && paths) paths.classed('sel', function (f) { const c = byNum.get(String(f.id).padStart(3, '0')); return !!c && c.iso3 === selected; });
  else draw();
}
