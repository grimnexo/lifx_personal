import { useState, type ReactNode } from 'react';
import { api } from '../api';
import { useApp } from '../context';
import { lightHex } from '../color';
import { reorderSubset } from '../order';
import { LightPicker } from '../components/LightPicker';
import { PatternEditorDialog } from '../components/PatternsDialog';
import { PageTitle, Sortable, btn, btnPrimary, btnSmall, card, input } from '../components/ui';
import type { Pattern } from '../types';

export function PatternsPage() {
  const { patterns, lights, groups, loaded, updatePatterns, startPattern, stopLights, ask, refresh } = useApp();
  const [editing, setEditing] = useState<Pattern | 'new' | null>(null);
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<'custom' | 'name' | 'steps'>('custom');
  const [selected, setSelected] = useState('');
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = patterns.find((p) => p.id === selected) ?? patterns[0];
  const visible = patterns.filter((p) => p.name.toLowerCase().includes(query.trim().toLowerCase()));
  if (sort === 'name') visible.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === 'steps') visible.sort((a, b) => a.steps.length - b.steps.length || a.name.localeCompare(b.name));
  const selectedMacs = lights.filter((l) => picked.has(l.mac)).map((l) => l.mac);
  async function persist(next: Pattern[]) {
    if (busy) return;
    setBusy(true); setError('');
    const r = await updatePatterns(next);
    setBusy(false);
    if (!r.ok) setError(r.error ?? 'Could not save patterns.');
  }
  async function importStandard() {
    setBusy(true); setError('');
    const r = await api('patterns/standard', 'POST');
    if (!r.ok) setError(r.error ?? 'Import failed');
    await refresh(); setBusy(false);
  }
  function remove(p: Pattern) {
    ask('Delete pattern "' + p.name + '"? Scenes using it will skip it.', 'Delete pattern', () => { void persist(patterns.filter((x) => x.id !== p.id)); });
  }
  function tile(p: Pattern, grip?: ReactNode, dragging = false) {
    const running = lights.filter((l) => l.online && l.pattern?.id === p.id).length;
    return <article className={card + (dragging ? ' ring-2 ring-acc' : '')}>
      <div className="flex items-start gap-2">{grip}<div className="min-w-0 flex-1"><h2 className="break-words font-semibold">{p.name}</h2><p className="m-0 text-[.8rem] text-mut">{p.steps.length} steps · {Math.round(p.steps.reduce((n, s) => n + s.seconds, 0) * 10) / 10}s cycle{running ? ' · ' + running + ' active' : ''}</p></div></div>
      <div className="flex h-5 overflow-hidden rounded-md border border-line" aria-label="Pattern color sequence">{p.steps.map((s, i) => <span key={i} title={s.seconds + 's · ' + s.b + '%'} style={{ background: lightHex(s), flex: Math.max(.5, s.seconds) }} />)}</div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={active?.id === p.id ? btnPrimary : btnSmall} onClick={() => setSelected(p.id)}>{active?.id === p.id ? 'Selected' : 'Select'}</button>
        <button type="button" className={btnSmall} disabled={busy} onClick={() => setEditing(p)}>Edit</button>
        <button type="button" className={btnSmall} disabled={busy} onClick={() => remove(p)}>Delete</button>
      </div>
    </article>;
  }
  return <>
    <PageTitle title="Patterns" subtitle="Create, organize and run reusable lighting sequences."><button type="button" className={btnPrimary} disabled={!loaded || busy} onClick={() => setEditing('new')}>New pattern</button><button type="button" className={btnSmall} disabled={!loaded || busy} onClick={() => void importStandard()}>Add standard patterns</button></PageTitle>
    <div className="mb-4 flex flex-wrap gap-2">
      <input className={input + ' max-w-sm'} aria-label="Search patterns" placeholder="Search patterns" value={query} onChange={(e) => setQuery(e.target.value)} />
      <select className={input + ' !w-auto'} aria-label="Sort patterns" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}><option value="custom">Custom order</option><option value="name">Name</option><option value="steps">Step count</option></select>
    </div>
    {error && <p role="alert" className="text-danger">{error}</p>}
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(280px,0.75fr)]">
      <section aria-label="Pattern library">
        {!loaded ? <p className="text-mut">Loading patterns…</p> : !visible.length ? <p className="text-mut">{patterns.length ? 'No matching patterns.' : 'No patterns yet. Create one to get started.'}</p> : sort === 'custom' && !query.trim() && !busy ? <Sortable ids={visible.map((p) => p.id)} className="grid gap-3" onCommit={(ids) => { void persist(reorderSubset(patterns, ids)); }}>{(id, grip, dragging) => { const p = patterns.find((p) => p.id === id); return p ? tile(p, grip('cursor-grab px-2 py-1 text-mut', p.name), dragging) : null; }}</Sortable> : <div className="grid gap-3">{visible.map((p) => <div key={p.id}>{tile(p)}</div>)}</div>}
      </section>
      {active && <section className={card + ' lg:sticky lg:top-20'} aria-label="Apply pattern">
        <h2 className="text-lg font-semibold">Apply a pattern</h2>
        <select aria-label="Pattern" className={input} value={active.id} onChange={(e) => setSelected(e.target.value)}>{patterns.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <p className="m-0 text-[.85rem] text-mut">Select lights or groups. Standalone patterns start only on powered-on, online lights.</p>
        <LightPicker lights={lights} groups={groups} selected={picked} onChange={setPicked} />
        <div className="flex flex-wrap gap-2"><button className={btnPrimary} type="button" disabled={!selectedMacs.length} onClick={() => startPattern(selectedMacs, active)}>Start on selected</button><button type="button" className={btn} disabled={!selectedMacs.length} onClick={() => stopLights(selectedMacs)}>Stop on selected</button></div>
      </section>}
    </div>
    {editing && <PatternEditorDialog pattern={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
  </>;
}
