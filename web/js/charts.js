// Evidence charts (d3 loaded as a global from vendor/). All text via .text() (textContent).
import { h, attachTip } from './dom.js';
import { isNum, num, zsev } from './format.js';
const d3 = window.d3;

const arts = (s) => (isNum(s.n_articles) ? s.n_articles : s.n_events);
const hourOf = (b) => b.slice(11, 13);
function xTicks(series) {
  // label every 6th bucket counted back from the newest, with the date at 00
  const out = [];
  for (let i = series.length - 1; i >= 0; i -= 6) out.push(i);
  return out;
}

// Size-to-container: the chart is built at the host's pixel width (1 SVG unit = 1 CSS px) and rebuilt, debounced, when it changes.
function fit(build, height) {
  const host = h('div', { class: 'chart-fit', style: `min-height:${height}px` });
  let w = 0, timer = 0;
  const draw = () => {
    const nw = Math.floor(host.clientWidth);
    if (nw < 1 || nw === w) return;
    w = nw;
    host.replaceChildren(build(Math.max(nw, 220)));
  };
  new ResizeObserver(() => { clearTimeout(timer); timer = setTimeout(draw, w ? 120 : 0); }).observe(host);
  return host;
}

// Hourly event counts: bars, current hour highlighted, median line.
export function baselineChart(series, median, volumeZ) { return fit((W) => baselineSvg(series, median, volumeZ, W), 214); }
function baselineSvg(series, median, volumeZ, W) {
  const H = 214, m = { l: 40, r: 10, t: 14, b: 48 };
  const svg = d3.create('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img');
  const cur = series.find((s) => s.is_current) || series[series.length - 1];
  svg.attr('aria-label', `Bar chart of distinct articles per hour in UTC over ${series.length} hours. Current hour ${cur ? arts(cur) : '?'} articles, baseline median ${num(median)}.`);
  const x = d3.scaleBand().domain(series.map((_, i) => i)).range([m.l, W - m.r]).paddingInner(0.18);
  const maxY = Math.max(d3.max(series, (s) => arts(s)) || 1, isNum(median) ? median : 0);
  const y = d3.scaleLinear().domain([0, maxY * 1.1]).nice().range([H - m.b, m.t]);

  const grid = svg.append('g').attr('class', 'grid axis');
  for (const t of y.ticks(4)) {
    grid.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(t)).attr('y2', y(t));
    svg.append('text').attr('x', m.l - 5).attr('y', y(t) + 3).attr('text-anchor', 'end').text(t);
  }
  const lvl = zsev(volumeZ) || 2;
  svg.append('g').selectAll('rect').data(series).join('rect')
    .attr('class', (s) => 'bar' + (s.is_current ? ' cur lvl-' + lvl : ''))
    .attr('x', (_, i) => x(i)).attr('width', x.bandwidth())
    .attr('y', (s) => y(arts(s))).attr('height', (s) => y(0) - y(arts(s)))
    .append('title').text((s) => `${s.bucket.slice(0, 10)} ${hourOf(s.bucket)}:00Z: ${arts(s)} articles` + (isNum(s.n_events) ? ` (${s.n_events} coded events)` : '') + (s.is_current ? ', current hour' : ''));
  svg.append('line').attr('class', 'axis').attr('stroke', 'var(--chart-axis)').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(0)).attr('y2', y(0));
  if (isNum(median)) {
    svg.append('line').attr('class', 'median').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(median)).attr('y2', y(median));
    svg.append('text').attr('class', 'medtxt').attr('x', m.l + 4).attr('y', y(median) - 4).text(`median ${num(median, median % 1 ? 1 : 0)}`);
  }
  for (const i of xTicks(series)) {
    const hr = hourOf(series[i].bucket);
    const cx = x(i) + x.bandwidth() / 2;
    svg.append('text').attr('x', cx).attr('y', H - m.b + 13).attr('text-anchor', 'middle').text(hr);
    if (hr === '00') svg.append('text').attr('x', cx).attr('y', H - m.b + 28).attr('text-anchor', 'middle').text(series[i].bucket.slice(5, 10));
  }
  svg.append('text').attr('x', m.l).attr('y', H - 3).text(W < 380 ? 'hour of day, UTC' : 'hour of day, UTC (bars = distinct articles per hour)');
  svg.append('text').attr('x', 2).attr('y', 9).text('articles / h');
  return svg.node();
}

// Mean tone per hour, as a line with a zero reference.
export function toneChart(series) { return fit((W) => toneSvg(series, W), 126); }
function toneSvg(series, W) {
  const H = 126, m = { l: 40, r: 10, t: 8, b: 34 };
  const pts = series.filter((s) => isNum(s.mean_tone));
  const svg = d3.create('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img');
  if (!pts.length) return svg.node();
  const cur = pts[pts.length - 1];
  svg.attr('aria-label', `Line chart of mean tone per hour. Latest ${num(cur.mean_tone)}. Negative is more negative coverage.`);
  const x = d3.scaleLinear().domain([0, series.length - 1]).range([m.l, W - m.r]);
  const ext = d3.extent(pts, (s) => s.mean_tone);
  const lo = Math.min(ext[0], 0), hi = Math.max(ext[1], 0);
  const pad = (hi - lo || 1) * 0.12;
  const y = d3.scaleLinear().domain([lo - pad, hi + pad]).nice().range([H - m.b, m.t]);
  for (const t of y.ticks(3)) {
    svg.append('line').attr('class', 'grid').attr('stroke', 'var(--chart-grid)').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(t)).attr('y2', y(t));
    svg.append('text').attr('x', m.l - 5).attr('y', y(t) + 3).attr('text-anchor', 'end').text(t);
  }
  svg.append('line').attr('class', 'zero').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(0)).attr('y2', y(0));
  const idx = new Map(series.map((s, i) => [s, i]));
  svg.append('path').attr('class', 'tline').attr('d', d3.line().x((s) => x(idx.get(s))).y((s) => y(s.mean_tone))(pts));
  svg.append('circle').attr('class', 'tdot').attr('r', 3).attr('cx', x(idx.get(cur))).attr('cy', y(cur.mean_tone));
  for (const i of xTicks(series)) svg.append('text').attr('x', x(i)).attr('y', H - m.b + 13).attr('text-anchor', 'middle').text(hourOf(series[i].bucket));
  svg.append('text').attr('x', m.l).attr('y', H - 4).text(W < 380 ? 'hour, UTC' : 'hour, UTC (line = mean tone; below 0 is negative)');
  return svg.node();
}

// Compact bar sparkline with axes for the country view (72 hourly points).
export function miniBars(series, label) { return fit((W) => miniSvg(series, label, W), 124); }
function miniSvg(series, label, W) {
  const H = 124, m = { l: 34, r: 6, t: 8, b: 32 };
  const svg = d3.create('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img');
  const tot = d3.sum(series, (s) => arts(s));
  svg.attr('aria-label', `${label}: ${tot} articles over the last ${series.length} hours.`);
  const x = d3.scaleBand().domain(series.map((_, i) => i)).range([m.l, W - m.r]).paddingInner(0.15);
  const y = d3.scaleLinear().domain([0, d3.max(series, (s) => arts(s)) || 1]).nice().range([H - m.b, m.t]);
  for (const t of y.ticks(3)) {
    svg.append('line').attr('stroke', 'var(--chart-grid)').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(t)).attr('y2', y(t));
    svg.append('text').attr('x', m.l - 4).attr('y', y(t) + 3).attr('text-anchor', 'end').text(t);
  }
  svg.append('g').selectAll('rect').data(series).join('rect').attr('class', 'bar')
    .attr('x', (_, i) => x(i)).attr('width', x.bandwidth()).attr('y', (s) => y(arts(s))).attr('height', (s) => y(0) - y(arts(s)))
    .append('title').text((s) => `${s.bucket}:00Z, ${arts(s)} articles`);
  for (const i of xTicks(series).filter((_, k) => k % 2 === 0)) svg.append('text').attr('x', x(i) + x.bandwidth() / 2).attr('y', H - m.b + 12).attr('text-anchor', 'middle').text(hourOf(series[i].bucket));
  svg.append('text').attr('x', m.l).attr('y', H - 3).text('hour, UTC');
  return svg.node();
}

// Score parts: a stacked bar with labels and a tooltip showing the formula.
export const PART_DEFS = [
  ['volume', 'Volume', '0.25 x volume z'],
  ['tone', 'Tone', '0.15 x negative tone z'],
  ['breadth', 'Breadth', '0.2 x ln(1 + domains)'],
  ['recency', 'Recency', '0.5 x 0.5^(age h / 24)'],
];
export function scoreParts(parts, score) {
  const vals = PART_DEFS.map(([k]) => (isNum(parts && parts[k]) ? Math.max(0, parts[k]) : 0));
  const s = vals.reduce((a, b) => a + b, 0);
  const formula = `score = 100 x (1 - e^-s)\ns = volume + tone + breadth + recency\n` +
    PART_DEFS.map(([k, l, f], i) => `${l.padEnd(8)} ${vals[i].toFixed(2)}  (${f})`).join('\n') +
    `\ns = ${s.toFixed(2)}  ->  ${(100 * (1 - Math.exp(-s))).toFixed(1)}` + (isNum(score) ? `  (stored ${num(score)})` : '');
  const bar = h('div', { class: 'partbar', tabindex: '0', role: 'img', 'aria-label': 'Score breakdown. ' + formula.replace(/\n/g, '. ') },
    PART_DEFS.map((_, i) => h('i', { style: `width:${s ? (vals[i] / s) * 100 : 25}%;background:var(--part-${i + 1})` })));
  attachTip(bar, formula);
  const legend = h('div', { class: 'partlegend' },
    PART_DEFS.map(([, l], i) => h('span', {}, h('b', { style: `background:var(--part-${i + 1})` }), `${l} ${vals[i].toFixed(2)}`)));
  return h('div', { class: 'parts' }, bar, legend);
}
