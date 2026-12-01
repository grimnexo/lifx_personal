import { useState } from 'react';
import { useApp } from '../context';
import { hexToHsb, hueSat, lightHex } from '../color';
import type { Pattern, PatternStep } from '../types';
import { Modal, arrayMove, btn, btnPrimary, btnSmall, input } from './ui';

const MAX_STEPS = 32;

export function PatternEditorDialog({ pattern, onClose }: { pattern: Pattern | null; onClose: () => void }) {
  return <Modal open wide onClose={onClose} labelledBy="patternsTitle"><PatternEditor pattern={pattern} onDone={onClose} onClose={onClose} /></Modal>;
}

function PatternEditor({
  pattern,
  onDone,
  onClose,
}: {
  pattern: Pattern | null;
  onDone: () => void;
  onClose: () => void;
}) {
  const { patterns, updatePatterns } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [name, setName] = useState(pattern?.name ?? '');
  const [steps, setSteps] = useState<PatternStep[]>(
    pattern?.steps ?? [{ ...hexToHsb('#ff0000'), k: 3500, seconds: 2 }],
  );

  const setStep = (i: number, patch: Partial<PatternStep>) =>
    setSteps((s) => s.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  const setColor = (i: number, hex: string) => { const [h, s] = hueSat(hex); setStep(i, { h, s: s || 1 }); };

  function addStep() {
    setSteps((s) => [...s, { ...(s[s.length - 1] ?? { h: 0, s: 100, b: 100, k: 3500, seconds: 2 }) }]);
  }

  async function save() {
    const n = name.trim();
    if (!n || steps.length === 0 || busy) return;
    setBusy(true); setError('');
    const item: Pattern = { id: pattern?.id ?? newId(), name: n, steps };
    if (pattern && !patterns.some((p) => p.id === pattern.id)) { setError('Pattern was deleted. Close and reopen the editor.'); setBusy(false); return; }
    const r = await updatePatterns(pattern ? patterns.map((p) => (p.id === pattern.id ? item : p)) : [...patterns, item]);
    setBusy(false);
    if (r.ok) onDone(); else setError(r.error ?? 'Could not save pattern.');
  }

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <h2 id="patternsTitle" className="m-0 text-xl font-semibold">
          {pattern ? 'Edit pattern' : 'New pattern'}
        </h2>
        <button type="button" className={btnSmall} disabled={busy} onClick={onClose}>Close</button>
      </div>

      <label className="grid gap-1.5 text-[.9rem] font-medium">
        Name
        <input
          className={input}
          maxLength={40}
          placeholder="e.g. Ocean waves"
          value={name}
          autoFocus
          onChange={(e) => setName(e.target.value)}
        />
      </label>

      <div className="grid gap-2 sm:grid-cols-2">
        <span className="text-[.9rem] font-medium sm:col-span-2">Steps</span>
        {steps.map((s, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2 rounded-xl border border-line p-2">
            <span className="w-6 text-center text-[.85rem] tabular-nums text-mut">{i + 1}</span>
            <select aria-label={'Mode for step ' + (i + 1)} className={input + ' !w-auto'} value={s.s > 0 ? 'color' : 'white'} onChange={(e) => setStep(i, { s: e.target.value === 'white' ? 0 : 100 })}><option value="color">Color</option><option value="white">White</option></select>
            {s.s > 0 ? <input
              type="color"
              aria-label={`Color for step ${i + 1}`}
              value={lightHex(s)}
              onChange={(e) => setColor(i, e.target.value)}
              className="h-9 w-14 cursor-pointer rounded-lg border border-line bg-transparent p-0.5"
            /> : <input type="number" aria-label={"Kelvin for step " + (i + 1)} min={1500} max={9000} step={50} className={input + " !w-24"} value={s.k} onChange={(e) => setStep(i, { k: +e.target.value })} />}
            <label className="flex items-center gap-2 text-[.85rem] text-mut">Brightness {s.b}%<input type="range" min={0} max={100} value={s.b} onChange={(e) => setStep(i, { b: +e.target.value })} /></label>
            <label className="flex items-center gap-1.5 text-[.85rem] text-mut">
              Hold
              <input
                type="number"
                min={0.5}
                max={60}
                step={0.5}
                aria-label={`Seconds for step ${i + 1}`}
                value={s.seconds}
                onChange={(e) => setStep(i, { seconds: Number(e.target.value) })}
                className={`${input} w-20`}
              />
              s
            </label>
            <div className="ml-auto flex gap-1">
              <button type="button" className={btnSmall} disabled={i === 0} onClick={() => setSteps((x) => arrayMove(x, i, i - 1))} aria-label={`Move step ${i + 1} up`}>
                Up
              </button>
              <button
                type="button"
                className={btnSmall}
                disabled={i === steps.length - 1}
                onClick={() => setSteps((x) => arrayMove(x, i, i + 1))}
                aria-label={`Move step ${i + 1} down`}
              >
                Down
              </button>
              <button
                type="button"
                className={btnSmall}
                disabled={steps.length === 1}
                onClick={() => setSteps((x) => x.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
          </div>
        ))}
        <div>
          <button type="button" className={btnSmall} disabled={steps.length >= MAX_STEPS} onClick={addStep}>
            Add step
          </button>
        </div>
      </div>

      {error && <p role="alert" className="text-danger">{error}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" className={btn} disabled={busy} onClick={onDone}>
          Cancel
        </button>
        <button type="submit" className={btnPrimary} disabled={busy || !name.trim() || steps.length === 0 || steps.some((s) => !Number.isFinite(s.seconds) || s.seconds < 0.5 || s.seconds > 60 || s.k < 1500 || s.k > 9000)}>
          Save pattern
        </button>
      </div>
    </form>
  );
}


function newId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
}
