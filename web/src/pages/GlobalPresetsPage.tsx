import { useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../auth';
import { api } from '../api';
import { useApp } from '../context';
import { hueSat, lightHex } from '../color';
import { reorderSubset } from '../order';
import type { GlobalPreset } from '../types';
import { Modal, PageTitle, Field, Sortable, btn, btnPrimary, btnSmall, card, input, kelvin } from '../components/ui';

function description(p: GlobalPreset) {
  return [p.s ? lightHex(p) : p.k + ' K white', p.b === null ? 'Keep brightness' : p.b + '%', p.power === 'keep' ? 'Keep power' : 'Turn ' + p.power].join(' · ');
}

export function GlobalPresetsPage() {
  const { user } = useAuth();
  if (user?.role !== 'admin') return <Navigate to="/lights" replace />;
  return <GlobalPresetsManager />;
}

function GlobalPresetsManager() {
  const { globalPresets, loaded, saveGlobalPresets, ask, refresh } = useApp();
  const [editor, setEditor] = useState<GlobalPreset | 'new' | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function importStandard() {
    setBusy(true); setError('');
    const r = await api('admin/global-presets/standard', 'POST');
    if (!r.ok) setError(r.error ?? 'Import failed');
    await refresh(); setBusy(false);
  }
  async function save(next: GlobalPreset[]) {
    if (busy) return false;
    setBusy(true); setError('');
    const r = await saveGlobalPresets(next);
    setBusy(false);
    if (!r.ok) setError(r.error ?? 'Could not save global presets.');
    return r.ok;
  }
  return <>
    <PageTitle title="Global Presets" subtitle="Shared color and white-temperature presets that any user can apply to an individual light.">
      <button className={btnPrimary} type="button" disabled={!loaded || busy} onClick={() => setEditor('new')}>New preset</button>
      <button className={btnSmall} type="button" disabled={!loaded || busy} onClick={() => void importStandard()}>Add standard presets</button>
    </PageTitle>
    {error && <p role="alert" className="text-danger">{error}</p>}
    {!loaded ? <p className="text-mut">Loading presets…</p> : !globalPresets.length ? <p className="text-mut">No global presets yet. Create a common color or white setting to get started.</p> : <Sortable ids={globalPresets.map((p) => p.id)} className="grid gap-3" onCommit={(ids) => { if (!busy) void save(reorderSubset(globalPresets, ids)); }}>
      {(id, grip, dragging) => {
        const p = globalPresets.find((p) => p.id === id);
        if (!p) return null;
        return <article className={card + (dragging ? ' ring-2 ring-acc' : '')}>
          <div className="flex flex-wrap items-center gap-3">{grip('cursor-grab px-2 py-1 text-mut', p.name)}<span className="size-8 rounded-lg border border-line" style={{ background: lightHex(p) }} /><div className="min-w-0 flex-1"><h2 className="break-words font-semibold">{p.name}</h2><p className="m-0 text-[.85rem] text-mut">{description(p)}</p></div>
          <button type="button" className={btnSmall} disabled={busy} onClick={() => setEditor(p)}>Edit</button>
          <button type="button" className={btnSmall} disabled={busy} onClick={() => ask('Delete "' + p.name + '"?', 'Delete preset', () => { void save(globalPresets.filter((x) => x.id !== p.id)); })}>Delete</button></div>
        </article>;
      }}
    </Sortable>}
    {editor && <PresetForm preset={editor === 'new' ? null : editor} busy={busy} error={error} onClose={() => { if (!busy) { setEditor(null); setError(''); } }} onSave={async (p) => {
      if (editor !== 'new' && !globalPresets.some((x) => x.id === p.id)) { setError('Preset was deleted. Close and reopen the editor.'); return; }
      if (await save(editor === 'new' ? [...globalPresets, p] : globalPresets.map((x) => x.id === p.id ? p : x))) setEditor(null);
    }} />}
  </>;
}

function PresetForm({ preset, busy, error, onClose, onSave }: { preset: GlobalPreset | null; busy: boolean; error: string; onClose: () => void; onSave: (p: GlobalPreset) => Promise<void> }) {
  const [draft, setDraft] = useState<GlobalPreset>(() => preset ? { ...preset } : { id: 'gp' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10), name: '', h: 0, s: 0, k: 2700, b: null, power: 'keep' });
  const patch = (p: Partial<GlobalPreset>) => setDraft((d) => ({ ...d, ...p }));
  function submit(e: FormEvent) { e.preventDefault(); if (!busy && draft.name.trim()) void onSave({ ...draft, name: draft.name.trim() }); }
  return <Modal open onClose={onClose} onCancel={onClose} labelledBy="globalPresetTitle">
    <form className="grid gap-4" onSubmit={submit}>
      <h2 id="globalPresetTitle" className="text-xl font-semibold">{preset ? 'Edit global preset' : 'New global preset'}</h2>
      <fieldset disabled={busy} className="grid min-w-0 gap-3 border-0 p-0">
        <Field label="Name"><input autoFocus required maxLength={80} className={input} value={draft.name} onChange={(e) => patch({ name: e.target.value })} /></Field>
        <Field label="Color mode"><select className={input} value={draft.s > 0 ? 'color' : 'white'} onChange={(e) => patch({ s: e.target.value === 'white' ? 0 : 100 })}><option value="white">White temperature</option><option value="color">Color</option></select></Field>
        {draft.s > 0 ? <Field label="Color"><input type="color" className="h-10 w-full" value={lightHex(draft)} onChange={(e) => { const [h, s] = hueSat(e.target.value); patch({ h, s: s || 1 }); }} /></Field> : <Field label={'White temperature · ' + draft.k + ' K'}><input className={kelvin} type="range" min={1500} max={9000} step={50} value={draft.k} onChange={(e) => patch({ k: +e.target.value })} /></Field>}
        <label className="flex items-center gap-2"><input type="checkbox" checked={draft.b !== null} onChange={(e) => patch({ b: e.target.checked ? 100 : null })} /> Set brightness</label>
        {draft.b !== null && <Field label={'Brightness · ' + draft.b + '%'}><input type="range" min={0} max={100} value={draft.b} onChange={(e) => patch({ b: +e.target.value })} /></Field>}
        <Field label="Power when applied"><select className={input} value={draft.power} onChange={(e) => patch({ power: e.target.value as GlobalPreset['power'] })}><option value="keep">Keep current power</option><option value="on">Turn on</option><option value="off">Turn off</option></select></Field>
        <div className="flex items-center gap-3 rounded-lg border border-line p-3"><span className="size-10 rounded-lg border border-line" style={{ background: lightHex(draft) }} /><span className="text-sm text-mut">{description(draft)}</span></div>
      </fieldset>
      {error && <p role="alert" className="text-danger">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btn} disabled={busy} onClick={onClose}>Cancel</button><button type="submit" className={btnPrimary} disabled={busy || !draft.name.trim()}>{busy ? 'Saving…' : 'Save preset'}</button></div>
    </form>
  </Modal>;
}
