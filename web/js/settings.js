import { h, clear, toast } from './dom.js';
import { api, ApiError } from './api.js';

const RULES = [
  ['refresh_minutes', 'Refresh interval (minutes)', 5, 240, 1, 'How often the background ingest runs. 5 to 240.'],
  ['backfill_hours', 'Backfill window (hours)', 24, 168, 1, 'History fetched on first run. Baselines need at least 24. 24 to 168.'],
  ['z_threshold', 'Anomaly z threshold', 2, 10, 0.1, 'Robust z-score needed to raise an anomaly. 2 to 10.'],
  ['cluster_threshold', 'Cluster similarity threshold', 0.1, 0.9, 0.05, 'Cosine similarity needed to join a cluster. 0.1 to 0.9.'],
];

export async function openSettings(dlg, onSaved) {
  clear(dlg).append(h('div', { class: 'dlg-inner' }, h('h2', { id: 'settings-title' }, 'Settings'), h('p', { class: 'muted', role: 'status' }, 'Loading settings')));
  dlg.showModal();
  let cur, srcs = [];
  try {
    cur = await api.get('/settings');
    try { srcs = (await api.get('/sources')).items || []; } catch { /* fall back to enabled list */ }
  } catch (e) {
    clear(dlg).append(h('div', { class: 'dlg-inner' }, h('div', { class: 'dlg-head' }, h('h2', { id: 'settings-title' }, 'Settings'), h('button', { class: 'btn', type: 'button', onclick: () => dlg.close() }, 'Close')),
      h('div', { class: 'state err', role: 'alert' }, h('strong', {}, 'Could not load settings'), e.message, h('div', {}, h('button', { class: 'btn', type: 'button', onclick: () => openSettings(dlg, onSaved) }, 'Retry')))));
    return;
  }
  const keys = new Set([...(srcs.map((s) => s.key)), ...(cur.enabled_sources || [])]);
  const nameOf = Object.fromEntries(srcs.map((s) => [s.key, s.name]));
  const inputs = {}, errs = {};
  const msg = h('div', { class: 'dlg-msg', role: 'status', 'aria-live': 'polite' });
  let confirming = false;

  const rows = RULES.map(([k, label, min, max, step, hint]) => {
    const inp = h('input', { id: 's-' + k, type: 'number', min, max, step, value: cur[k], required: true, 'aria-describedby': `s-${k}-h s-${k}-e` });
    const er = h('div', { class: 'err', id: `s-${k}-e`, role: 'alert' });
    inputs[k] = inp; errs[k] = er;
    return h('div', { class: 'frow' }, h('label', { for: 's-' + k }, label), inp, h('div', { class: 'hint', id: `s-${k}-h` }, hint), er);
  });
  const checks = [...keys].map((k) => {
    const cb = h('input', { type: 'checkbox', value: k, id: 'src-' + k }); cb.checked = (cur.enabled_sources || []).includes(k);
    return h('label', {}, cb, nameOf[k] || k);
  });
  const model = h('input', { id: 's-model', type: 'checkbox' });
  model.checked = !!cur.model_summary && !!cur.model_key_present;
  model.disabled = !cur.model_key_present;

  const saveBtn = h('button', { class: 'btn primary', type: 'submit' }, 'Save');
  const cancelBtn = h('button', { class: 'btn', type: 'button', onclick: () => dlg.close() }, 'Close');

  function collect() {
    const out = {}; let ok = true;
    for (const [k, , min, max] of RULES) {
      const raw = inputs[k].value.trim(); const v = Number(raw);
      let m = '';
      if (raw === '' || !Number.isFinite(v)) m = 'Enter a number.';
      else if (v < min || v > max) m = `Must be between ${min} and ${max}.`;
      else if ((k === 'refresh_minutes' || k === 'backfill_hours') && !Number.isInteger(v)) m = 'Must be a whole number.';
      errs[k].textContent = m; inputs[k].setAttribute('aria-invalid', String(!!m));
      if (m) ok = false; else out[k] = v;
    }
    const en = [...dlg.querySelectorAll('.checks input:checked')].map((c) => c.value);
    out.enabled_sources = en;
    if (!en.length) { msg.className = 'dlg-msg bad'; msg.textContent = 'Enable at least one source.'; ok = false; }
    out.model_summary = cur.model_key_present ? model.checked : false;
    return ok ? out : null;
  }

  const form = h('form', { class: 'set-form', novalidate: true, onsubmit: async (ev) => {
    ev.preventDefault();
    msg.className = 'dlg-msg'; msg.textContent = '';
    const body = collect();
    if (!body) { if (!msg.textContent) { msg.className = 'dlg-msg bad'; msg.textContent = 'Fix the highlighted fields.'; } const bad = dlg.querySelector('[aria-invalid="true"]'); if (bad) bad.focus(); return; }
    if (!confirming) {
      confirming = true; saveBtn.textContent = 'Confirm save'; cancelBtn.textContent = 'Cancel';
      msg.textContent = 'Apply these settings? The next refresh uses them.'; return;
    }
    saveBtn.disabled = true;
    try {
      const saved = await api.put('/settings', body);
      msg.className = 'dlg-msg good'; msg.textContent = 'Settings saved.';
      toast('Settings saved.');
      confirming = false; saveBtn.textContent = 'Save'; cancelBtn.textContent = 'Close';
      onSaved && onSaved(saved);
    } catch (e) {
      msg.className = 'dlg-msg bad'; msg.textContent = (e instanceof ApiError && e.status === 422 ? 'Rejected by server: ' : 'Not saved: ') + e.message;
      confirming = false; saveBtn.textContent = 'Save';
    } finally { saveBtn.disabled = false; }
  } },
    rows,
    h('fieldset', {}, h('legend', {}, 'Enabled sources'), h('div', { class: 'checks' }, checks)),
    h('fieldset', {}, h('legend', {}, 'Model summary'),
      h('label', { style: 'display:flex;gap:6px;align-items:center' }, model, 'Write an extra model summary for each event'),
      h('div', { class: 'hint muted', style: 'margin-top:4px' }, cur.model_key_present
        ? 'The summary appears in a separate block and never replaces the computed synthesis.'
        : 'Disabled: no model API key is configured on the server. Set ANTHROPIC_API_KEY in the environment and restart to enable it.')),
    h('div', { class: 'dlg-foot' }, msg, cancelBtn, saveBtn));
  form.addEventListener('input', () => { if (confirming) { confirming = false; saveBtn.textContent = 'Save'; msg.textContent = ''; } });

  clear(dlg).append(h('div', { class: 'dlg-inner' }, h('div', { class: 'dlg-head' }, h('h2', { id: 'settings-title' }, 'Settings')), form));
  const first = dlg.querySelector('input'); if (first) first.focus();
}
