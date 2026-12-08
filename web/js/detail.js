import { h, clear, reducedMotion } from './dom.js';
import { api, ApiError } from './api.js';
import { KIND_TAG, chip, int, isNum, keyNumber, num, safeUrl, sev, utc, zsev } from './format.js';
import { baselineChart, scoreParts, toneChart } from './charts.js';

export function createDetail(root, { onBack, onCountry }) {
  let seq = 0, currentId = null;

  function placeholder(text, sub) {
    clear(root).append(h('div', { class: 'state' }, h('strong', {}, text), sub || ''));
  }
  const rowsOf = (ev) => ev.documents || [];

  function highlight(n) {
    const li = root.querySelector(`#src-${n}`);
    if (!li) return;
    root.querySelectorAll('.src.hl').forEach((x) => x.classList.remove('hl'));
    li.classList.add('hl');
    const box = root.getBoundingClientRect(), r = li.getBoundingClientRect();
    root.scrollTo({ top: root.scrollTop + (r.top - box.top) - (box.height - r.height) / 2, behavior: reducedMotion() ? 'auto' : 'smooth' });
    li.setAttribute('tabindex', '-1'); li.focus({ preventScroll: true });
  }

  function why(e) {
    if (e.kind === 'anomaly') {
      const vol = isNum(e.volume_z) ? `volume z ${num(e.volume_z)}` : null;
      const tone = isNum(e.tone_z) ? `tone z ${num(e.tone_z)}` : null;
      return `${int(e.observed)} distinct articles were published in the latest hour, against a baseline median of ${num(e.baseline_median)} articles per hour over ${int(e.baseline_n)} hours (${[vol, tone].filter(Boolean).join(', ')}).`;
    }
    if (e.kind === 'cluster') return `${int(e.n_docs)} stored non-duplicate documents from ${int(e.n_domains)} distinct domains share closely related wording.`;
    return 'Raised by an official alert feed. The alert comes from a single authoritative source.';
  }

  function facts(e) {
    const f = [];
    const add = (v, k, cls, tip) => f.push(h('div', { class: 'fact', title: tip }, h('span', { class: 'v ' + (cls || '') }, v), h('span', { class: 'k' }, k)));
    if (e.kind === 'anomaly') {
      add(int(e.observed), 'articles, latest hour', '', 'Distinct articles in the newest complete hour. This is the scored measure.');
      add(num(e.baseline_median), 'median articles / h', '', 'Median distinct articles per hour over the baseline.');
      add(int(e.baseline_n), 'baseline hours');
      if (isNum(e.volume_z)) add(num(e.volume_z), 'volume z', 'sev-' + zsev(e.volume_z), 'Robust z-score of the latest hour against the baseline.');
      if (isNum(e.tone_z)) add(num(e.tone_z), 'tone z', 'sev-' + zsev(e.tone_z), 'Robust z-score of mean tone. Negative means more negative coverage.');
    } else {
      add(int(e.n_docs), 'stored sources', '', 'Documents kept as evidence for this event. Not the total volume.');
      add(int(e.n_domains), 'domains among stored sources');
    }
    return h('div', { class: 'facts' }, f);
  }

  function countryRow(e) {
    const cs = e.countries || [];
    if (!cs.length) return [h('span', { class: 'muted' }, 'no country attributed')];
    const shown = cs.slice(0, 3);
    const out = shown.map((c) => h('button', { class: 'linkbtn', type: 'button', title: 'Open country view', onclick: () => onCountry(c.iso3) }, `${c.name} (${c.iso3})`));
    if (cs.length > 3) {
      const rest = cs.slice(3);
      const more = h('button', { class: 'linkbtn', type: 'button', 'aria-expanded': 'false', title: rest.map((c) => c.name).join(', '), onclick: () => {
        more.replaceWith(...rest.map((c) => h('button', { class: 'linkbtn', type: 'button', onclick: () => onCountry(c.iso3) }, `${c.name} (${c.iso3})`)));
      } }, `+${rest.length} more`);
      out.push(more);
    }
    return out;
  }

  function synthesis(e) {
    const syn = e.synthesis || {};
    const sents = syn.sentences || [];
    const nDocs = rowsOf(e).length;
    const ul = h('ul', { class: 'syn' }, sents.map((s) => h('li', {}, s.text, ' ',
      (s.cites || []).filter((n) => n >= 1 && n <= nDocs).map((n) => h('button', {
        class: 'cite', type: 'button', 'aria-label': `Source ${n}`, title: `Go to source ${n}`, onclick: () => highlight(n),
      }, `[${n}]`)))));
    const sec = h('section', { class: 'sect', 'aria-labelledby': 'h-syn' },
      h('h3', { id: 'h-syn' }, 'Synthesis',
        h('span', { class: 'chip lab-cached', title: 'Sentences are templates filled with stored numbers and sources. No model involved.' }, syn.method === 'computed-template' || !syn.method ? 'Computed from stored sources' : String(syn.method))),
      sents.length ? ul : h('p', { class: 'muted' }, 'No cited sentences could be built for this event.'));
    const ms = e.model_summary;
    if (ms && (ms.sentences || []).length) {
      sec.append(h('div', { class: 'modelbox' }, h('h4', {}, 'Model-written summary', ms.model ? ` (${ms.model})` : ''),
        h('ul', { class: 'syn' }, ms.sentences.map((s) => h('li', {}, s.text, ' ',
          (s.cites || []).filter((n) => n >= 1 && n <= nDocs).map((n) => h('button', { class: 'cite', type: 'button', 'aria-label': `Source ${n}`, onclick: () => highlight(n) }, `[${n}]`)))))));
    }
    return sec;
  }

  function sources(e) {
    const docs = rowsOf(e);
    return h('section', { class: 'sect', 'aria-labelledby': 'h-src' }, h('h3', { id: 'h-src' }, `Sources`, h('span', { class: 'sub' }, `${docs.length} stored as evidence`)),
      docs.length ? h('ol', { class: 'srcs', 'aria-label': 'Sources' }, docs.map((d, i) => {
        const n = d.n ?? i + 1;
        const u = safeUrl(d.url);
        const title = d.title || d.url || '(untitled)';
        return h('li', { class: 'src', id: 'src-' + n },
          h('span', { class: 'n' }, `[${n}]`),
          h('div', {},
            h('div', { class: 't' }, u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, title) : title, !u && h('span', { class: 'muted' }, ' (link withheld: not http or https)')),
            h('div', { class: 'm' },
              d.title_derived && h('span', { class: 'derived' }, 'title derived from URL'),
              h('span', {}, d.domain), h('span', {}, d.source_name || d.source_key), h('span', {}, utc(d.published_at)),
              isNum(d.tone) && h('span', { title: 'Document tone' }, 'tone ' + num(d.tone)), d.title_derived && d.data_label === 'estimated' ? null : chip(d.data_label))));
      })) : h('p', { class: 'muted' }, 'No stored sources.'));
  }

  function indicators(e) {
    const rows = e.indicators || [];
    if (!rows.length) return null;
    return h('section', { class: 'sect', 'aria-labelledby': 'h-ind' }, h('h3', { id: 'h-ind' }, 'Country indicators'), indicatorTable(rows));
  }

  function render(e) {
    currentId = e.id;
    const s = sev(e.score);
    const hasSeries = (e.series || []).length > 0;
    const node = h('article', { 'aria-labelledby': 'd-title' },
      h('button', { class: 'btn d-back', type: 'button', onclick: onBack }, 'Back to list'),
      h('header', { class: 'd-head' },
        h('h2', { id: 'd-title' }, e.title),
        h('div', { class: 'd-sub' }, h('span', { class: 'kind' }, KIND_TAG[e.kind] || e.kind), chip(e.data_label), e.topic && h('span', {}, e.topic),
          h('span', { class: 'dscore', title: 'Score out of 100. Breakdown below.' }, 'score ', h('b', { class: 'sev-' + s }, num(e.score))), h('span', { class: 'num' }, 'id ' + e.id),
          countryRow(e), h('span', {}, 'first seen ' + utc(e.first_seen)), h('span', {}, 'last seen ' + utc(e.last_seen)))),
      h('section', { class: 'sect', 'aria-labelledby': 'h-why' }, h('h3', { id: 'h-why' }, 'Why it was flagged'), h('p', { class: 'why' }, why(e)), facts(e)));
    if (e.kind === 'anomaly') {
      node.append(h('section', { class: 'sect', 'aria-labelledby': 'h-base' }, h('h3', { id: 'h-base' }, 'Baseline'),
        hasSeries ? h('div', {},
          h('div', { class: 'chart' }, baselineChart(e.series, e.baseline_median, e.volume_z)),
          h('p', { class: 'chart-cap' }, `Latest hour ${int(e.observed)} articles against median ${num(e.baseline_median)} (dashed line). The highlighted bar is the latest hour.`),
          h('div', { class: 'chart' }, toneChart(e.series)),
          h('p', { class: 'chart-cap' }, 'Mean tone per hour. Lower is more negative coverage.'))
          : h('p', { class: 'muted' }, 'No hourly series stored for this event.')));
    }
    node.append(synthesis(e), sources(e),
      h('section', { class: 'sect', 'aria-labelledby': 'h-score' }, h('h3', { id: 'h-score' }, 'Score breakdown'),
        e.score_parts ? scoreParts(e.score_parts, e.score) : h('p', { class: 'muted' }, 'No score breakdown available.')));
    const ind = indicators(e); if (ind) node.append(ind);
    clear(root).append(node);
    root.scrollTop = 0;
  }

  function failure(err, id) {
    currentId = null;
    const gone = err.status === 404;
    clear(root).append(
      h('button', { class: 'btn d-back', type: 'button', onclick: onBack }, 'Back to list'),
      h('div', { class: gone ? 'state' : 'state err', role: gone ? 'status' : 'alert' },
        h('strong', {}, gone ? 'This event is no longer in the current results' : 'Could not load event'),
        gone ? 'A refresh may have replaced or removed it. Pick another event from the list.' : (err instanceof ApiError ? err.message : String(err)),
        h('div', {}, gone ? h('button', { class: 'btn', type: 'button', onclick: onBack }, 'Clear selection') : h('button', { class: 'btn', type: 'button', onclick: () => { currentId = null; show(id); } }, 'Retry'))));
  }
  async function show(id) {
    if (id == null) { currentId = null; seq++; placeholder('No event selected', 'Pick one from the list. Use j and k to move, Enter to open.'); return; }
    if (id === currentId && root.firstChild && !root.querySelector('.state')) return;
    const my = ++seq;
    placeholder('Loading event');
    try {
      const e = await api.get('/events/' + id);
      if (my !== seq) return;
      render(e);
    } catch (err) {
      if (my !== seq) return;
      failure(err, id);
    }
  }
  // Re-fetch the open event in place after an ingest: keeps scroll, keeps old content if the server is briefly unreachable.
  async function reload() {
    const id = currentId;
    if (id == null) return;
    const my = ++seq, top = root.scrollTop;
    try {
      const e = await api.get('/events/' + id);
      if (my !== seq) return;
      render(e); root.scrollTop = top;
    } catch (err) {
      if (my !== seq) return;
      if (err.status === 404) failure(err, id);
    }
  }
  placeholder('No event selected', 'Pick one from the list.');
  return { show, reload, get id() { return currentId; } };
}

export function indicatorTable(rows) {
  return h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
    h('caption', { class: 'sr-only' }, 'Country indicators'),
    h('thead', {}, h('tr', {}, h('th', {}, 'Indicator'), h('th', {}, 'Period'), h('th', { class: 'num' }, 'Value'), h('th', {}, 'Source'), h('th', {}, 'Label'))),
    h('tbody', {}, rows.map((r) => h('tr', {},
      h('td', {}, r.name || r.code), h('td', { class: 'num' }, r.period),
      h('td', { class: 'num' }, isNum(r.value) ? `${Math.abs(r.value) >= 1000 ? int(r.value) : num(r.value, 2)}${r.unit ? ' ' + r.unit : ''}` : '–'),
      h('td', {}, r.source_name || r.source_key || ''), h('td', {}, chip(r.data_label)))))));
}
