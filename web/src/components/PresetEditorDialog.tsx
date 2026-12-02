import { useId, useRef, useState, type FormEvent } from 'react';
import { api } from '../api';
import { useApp } from '../context';
import { hueSat, lightHex, snapshotOf } from '../color';
import type { Group, Light, LightSnap, Preset } from '../types';
import { Modal, Field, btn, btnPrimary, btnSmall, input, kelvin, seg, Switch } from './ui';

type Snapshots = Record<string, LightSnap>;
type DraftLight = { mac: string; included: boolean; state: LightSnap };

function initialDraft(group: Group, preset: Preset | null, lights: Light[]): DraftLight[] {
  const current = snapshotOf(group.members, lights);
  return [...new Set(group.members)].map((mac) => {
    const saved = preset?.lights[mac];
    const state = saved ?? current[mac] ?? { label: mac, on: true, h: 0, s: 0, b: 100, k: 3500 };
    return { mac, included: !preset || !!saved, state: { ...state } };
  });
}

function configOf(rows: DraftLight[]): Snapshots {
  return Object.fromEntries(rows.filter((row) => row.included).map((row) => [row.mac, row.state]));
}

export function PresetEditorDialog({ group, preset, onClose }: { group: Group; preset: Preset | null; onClose: () => void }) {
  const { lights, savePreset, refresh } = useApp();
  const title = useId();
  const [id] = useState(() => preset?.id ?? 'p' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12));
  const [name, setName] = useState(preset?.name ?? 'Preset ' + ((group.presets?.length ?? 0) + 1));
  const [hidden, setHidden] = useState(!!preset?.hidden);
  const [rows, setRows] = useState(() => initialDraft(group, preset, lights));
  const [bulk, setBulk] = useState<LightSnap>(() => ({ ...(rows[0]?.state ?? { label: '', on: true, h: 0, s: 0, b: 100, k: 3500 }), label: 'Selected lights' }));
  const [expanded, setExpanded] = useState<string | null>(rows.length === 1 ? rows[0].mac : null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const originals = useRef<Snapshots>({});
  const [previewActive, setPreviewActive] = useState(false);
  const selectedCount = rows.filter((row) => row.included).length;
  const membershipChanged = [...new Set(group.members)].some((m) => !rows.some((row) => row.mac === m)) || rows.some((row) => !group.members.includes(row.mac));

  function update(mac: string, patch: Partial<LightSnap>) {
    setRows((prev) => prev.map((row) => row.mac === mac ? { ...row, state: { ...row.state, ...patch } } : row));
  }

  function begin() {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(true); setError(''); setMessage('');
    return true;
  }

  function finish() {
    busyRef.current = false;
    setBusy(false);
  }

  async function restore(): Promise<boolean> {
    const entries = Object.entries(originals.current);
    if (!entries.length) return true;
    // Restore using individual light endpoints even if the group was edited elsewhere.
    // Keep failed entries for an explicit retry.
    const results = await Promise.all(entries.map(async ([mac, c]) => {
      const r = await api('light/' + mac, 'POST', { h: c.h, s: c.s, b: c.b, k: c.k, power: c.on, transition: 0.3 });
      return { mac, ok: r.ok };
    }));
    for (const r of results) if (r.ok) delete originals.current[r.mac];
    const remaining = Object.keys(originals.current).length;
    setPreviewActive(remaining > 0);
    void refresh();
    if (remaining) setError('Could not send restoration commands to ' + remaining + ' light(s). Retry Restore before closing.');
    return remaining === 0;
  }

  async function preview() {
    if (!selectedCount || membershipChanged || !begin()) return;
    try {
      const draft = configOf(rows);
      const r = await api<{ before: Snapshots; skipped: string[] }>('group/' + group.id + '/preset-preview', 'POST', { lights: draft });
      if (!r.ok || !r.before) { setError(r.error ?? 'Preview failed. Check the server connection.'); return; }
      for (const [mac, state] of Object.entries(r.before)) {
        if (!originals.current[mac]) originals.current[mac] = state;
      }
      setPreviewActive(Object.keys(originals.current).length > 0);
      const sent = Object.keys(r.before).length;
      const skipped = r.skipped?.length ?? 0;
      setMessage(sent ? 'Preview sent to ' + sent + ' light(s).' + (skipped ? ' Skipped ' + skipped + ' offline or effect-running light(s).' : '') : 'No available lights to preview. You can still save the preset.');
      void refresh();
    } finally { finish(); }
  }

  async function restoreOnly() {
    if (!begin()) return;
    try { if (await restore()) setMessage('Previous light settings restored.'); }
    finally { finish(); }
  }

  async function cancel() {
    if (!begin()) return;
    try { if (await restore()) onClose(); }
    finally { finish(); }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !selectedCount || membershipChanged || !begin()) return;
    try {
      if (!(await restore())) return;
      const r = await savePreset(group.id, { id, name: name.trim(), hidden, lights: configOf(rows) }, !preset);
      if (!r.ok) { setError(r.error ?? 'Could not save preset. Your draft has been kept.'); return; }
      onClose();
    } finally { finish(); }
  }

  return (
    <Modal open onClose={onClose} onCancel={() => { void cancel(); }} labelledBy={title}>
      <form className="grid gap-4" onSubmit={save}>
        <div>
          <h2 id={title} className="m-0 text-xl font-semibold">{preset ? 'Edit preset' : 'New preset'}</h2>
          <p className="m-0 mt-1 text-[.9rem] text-mut">{group.name} · Configure lights without changing their current state.</p>
        </div>
        <fieldset disabled={busy} className="grid min-w-0 gap-4 border-0 p-0">
          <Field label="Preset name"><input className={input} required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <label className="flex items-center justify-between gap-2 text-[.9rem]">
            Hide preset (still available in routines)
            <Switch small checked={hidden} label="Hide preset" onChange={setHidden} />
          </label>
          <details className="rounded-xl border border-line p-3">
            <summary className="cursor-pointer font-medium">Set all included lights</summary>
            <div className="mt-3 grid gap-3">
              <LightControls state={bulk} onChange={(patch) => setBulk((c) => ({ ...c, ...patch }))} />
              <button type="button" className={btnSmall} disabled={!selectedCount} onClick={() => {
                const { on, h, s, b, k } = bulk;
                setRows((prev) => prev.map((row) => row.included ? { ...row, state: { ...row.state, on, h, s, b, k } } : row));
              }}>Apply to included lights</button>
            </div>
          </details>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold">Lights ({selectedCount}/{rows.length} included)</span>
            <div className="flex gap-2">
              <button type="button" className={btnSmall} onClick={() => setRows((prev) => prev.map((row) => ({ ...row, included: true })))}>Select all</button>
              <button type="button" className={btnSmall} onClick={() => setRows((prev) => prev.map((row) => ({ ...row, included: false })))}>Clear</button>
            </div>
          </div>
          <p className="m-0 text-[.8rem] text-mut">Excluded lights are left unchanged when the preset is applied.</p>
          {rows.map((row) => {
            const label = lights.find((l) => l.mac === row.mac)?.label ?? row.state.label;
            const online = lights.some((l) => l.mac === row.mac && l.online);
            const open = expanded === row.mac;
            return <section key={row.mac} className="grid gap-2 rounded-xl border border-line p-3" style={{ borderTop: '4px solid ' + lightHex(row.state) }}>
              <div className="flex items-center gap-2">
                <input type="checkbox" aria-label={'Include ' + label} checked={row.included} onChange={(e) => setRows((prev) => prev.map((r) => r.mac === row.mac ? { ...r, included: e.target.checked } : r))} />
                <button type="button" aria-expanded={open} className="min-w-0 flex-1 break-words text-left font-medium" onClick={() => setExpanded(open ? null : row.mac)}>{open ? '▾' : '▸'} {label}</button>
                <span className="text-[.75rem] text-mut">{online ? '' : 'Offline'}</span>
              </div>
              <p className="m-0 text-[.8rem] text-mut">{!row.included ? 'Excluded' : row.state.on ? (row.state.s > 0 ? lightHex(row.state) : row.state.k + ' K') + ' · ' + row.state.b + '%' : 'Off'}</p>
              {open && row.included && <LightControls state={row.state} onChange={(patch) => update(row.mac, patch)} />}
            </section>;
          })}
        </fieldset>
        {membershipChanged && <p role="alert" className="m-0 text-danger">Group membership changed. Cancel and reopen the editor.</p>}
        {previewActive && <p className="m-0 text-[.85rem] text-mut">Preview is active. Saving or cancelling sends the original settings back to the lights.</p>}
        {message && <p role="status" className="m-0 text-[.85rem] text-mut">{message}</p>}
        {error && <p role="alert" className="m-0 text-danger">{error}</p>}
        <div className="sticky bottom-0 grid gap-2 border-t border-line bg-card pt-3">
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btn} disabled={busy || !selectedCount || membershipChanged} onClick={() => void preview()}>Preview on lights</button>
            {previewActive && <button type="button" className={btnSmall} disabled={busy} onClick={() => void restoreOnly()}>Restore previous state</button>}
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" className={btn} disabled={busy} onClick={() => void cancel()}>Cancel</button>
            <button type="submit" className={btnPrimary} disabled={busy || !name.trim() || !selectedCount || membershipChanged}>{busy ? 'Working…' : 'Save preset'}</button>
          </div>
        </div>
      </form>
    </Modal>
  );
}

function LightControls({ state, onChange }: { state: LightSnap; onChange: (patch: Partial<LightSnap>) => void }) {
  return <div className="grid gap-3">
    <div className="flex items-center justify-between">
      <span className="text-[.9rem] font-medium">Power when applied</span>
      <Switch checked={state.on} label={'Power for ' + state.label} onChange={(on) => onChange({ on })} />
    </div>
    <div className="flex overflow-hidden rounded-full border border-line">
      <button type="button" aria-pressed={state.s > 0} className={seg(state.s > 0)} onClick={() => onChange({ s: state.s || 100 })}>Color</button>
      <button type="button" aria-pressed={state.s === 0} className={seg(state.s === 0)} onClick={() => onChange({ s: 0 })}>White</button>
    </div>
    {state.s > 0 ? <Field label="Color"><input type="color" value={lightHex(state)} className="h-10 w-full cursor-pointer rounded-lg border border-line bg-transparent" onChange={(e) => {
      const [h, s] = hueSat(e.target.value);
      onChange({ h, s: s || 1 });
    }} /></Field> : <Field label={'Warmth · ' + state.k + ' K'}><input type="range" className={kelvin} min={1500} max={9000} step={50} value={state.k} onChange={(e) => onChange({ k: +e.target.value })} /></Field>}
    <Field label={'Brightness · ' + state.b + '%'}><input type="range" min={0} max={100} value={state.b} className="w-full accent-acc" onChange={(e) => onChange({ b: +e.target.value })} /></Field>
  </div>;
}
