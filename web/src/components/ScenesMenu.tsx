import { useState } from 'react';
import { hexToHsb } from '../color';
import { useApp } from '../context';
import type { Scene } from '../types';
import { PatternsDialog } from './PatternsDialog';
import { SceneEditorDialog } from './SceneEditorDialog';
import { btnPrimary, btnSmall, input, seg } from './ui';

const row = 'flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-[.9rem] text-ink hover:bg-soft';

const sceneLightCount = (s: Scene) => new Set([...Object.keys(s.lights), ...s.patterns.flatMap((p) => p.lights)]).size;

export function ScenesMenu() {
  const { scenes, lights, groups, settings, recallScene, captureScene, applyToLights } = useApp();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState('');
  const [editor, setEditor] = useState<{ scene: Scene | null } | null>(null);
  const [patternsOpen, setPatternsOpen] = useState(false);
  const [scope, setScope] = useState<string[]>(['all']);
  const [includeOff, setIncludeOff] = useState(false);
  const onlineCount = lights.filter((l) => l.online).length;

  const inScope = new Set(
    scope.includes('all')
      ? lights.map((l) => l.mac)
      : [
          ...groups.filter((g) => scope.includes('g:' + g.id)).flatMap((g) => g.members),
        ],
  );
  const targets = lights.filter((l) => l.online && inScope.has(l.mac) && (includeOff || l.on)).map((l) => l.mac);
  const quickDisabled = targets.length === 0;

  function toggleScope(key: string) {
    if (key === 'all') return setScope(['all']);
    const next = scope.filter((k) => k !== 'all');
    setScope(next.includes(key) ? next.filter((k) => k !== key) : [...next, key]);
  }

  function save() {
    const n = name.trim();
    if (!n) return;
    captureScene(n);
    setName('');
    setNaming(false);
  }

  return (
    <div className="grid gap-4">
        <div className="grid gap-2 rounded-xl border border-line bg-card p-3">
          {scenes.length === 0 && (
            <p className="m-0 px-3 py-2 text-[.85rem] text-mut">
              No scenes yet. Save the current colors and brightness as a scene to recall later.
            </p>
          )}
          {scenes.map((s) => (
            <div key={s.id} className="flex items-center gap-1">
              <button
                type="button"
                role="menuitem"
                className={`${row} flex-1`}
                onClick={() => {
                  recallScene(s);
                }}
              >
                <span className="truncate">{s.name}</span>
                <span className="flex-none text-[.8rem] text-mut">{sceneLightCount(s)} lights</span>
              </button>
              <button
                type="button"
                aria-label={`Edit scene ${s.name}`}
                className="cursor-pointer rounded-lg border-0 bg-transparent px-2 py-1 text-[.8rem] text-mut hover:bg-soft hover:text-ink"
                onClick={() => {
                  setEditor({ scene: s });
                }}
              >
                Edit
              </button>
            </div>
          ))}
          {(settings.warm_presets.length > 0 || settings.favorite_colors.length > 0) && (
            <>
              <div className="my-1 h-px bg-line" />
              <p className="m-0 px-3 pt-1 text-[.8rem] text-mut">
                Quick colors for {targets.length} {targets.length === 1 ? 'light' : 'lights'}
              </p>
              <div role="group" aria-label="Lights to change" className="flex flex-wrap gap-1 px-3">
                <button type="button" aria-pressed={scope.includes('all')} className={seg(scope.includes('all'))} onClick={() => toggleScope('all')}>
                  All lights
                </button>
                {groups
                  .filter((g) => !g.hidden)
                  .map((g) => (
                    <button
                      key={g.id}
                      type="button"
                      aria-pressed={scope.includes('g:' + g.id)}
                      className={seg(scope.includes('g:' + g.id))}
                      onClick={() => toggleScope('g:' + g.id)}
                    >
                      {g.name}
                    </button>
                  ))}
              </div>
              <label className="flex cursor-pointer items-center gap-2 px-3 py-1 text-[.8rem] text-ink">
                <input type="checkbox" checked={includeOff} onChange={(e) => setIncludeOff(e.target.checked)} />
                Include lights that are off (turns them on)
              </label>
              <div className="flex flex-wrap items-center gap-1.5 px-3 pb-1">
                {settings.warm_presets.map((k) => (
                  <button
                    key={k}
                    type="button"
                    className={btnSmall}
                    disabled={quickDisabled}
                    onClick={() => {
                      applyToLights(
                        targets,
                        { ...(includeOff ? { power: true } : {}), s: 0, k },
                        { on: true, s: 0, k, fx: null },
                      );
                    }}
                  >
                    {k} K
                  </button>
                ))}
                {settings.favorite_colors.map((hex) => {
                  const { h, s, b } = hexToHsb(hex);
                  return (
                    <button
                      key={hex}
                      type="button"
                      aria-label={`Favorite color ${hex}`}
                      title={hex}
                      disabled={quickDisabled}
                      style={{ backgroundColor: hex }}
                      className="size-6 cursor-pointer rounded-full border border-line p-0 disabled:cursor-not-allowed disabled:opacity-40"
                      onClick={() => {
                        applyToLights(
                          targets,
                          { ...(includeOff ? { power: true } : {}), h, s, b },
                          { on: true, h, s, b, fx: null },
                        );
                      }}
                    />
                  );
                })}
              </div>
            </>
          )}
          <div className="my-1 h-px bg-line" />
          {naming ? (
            <form
              className="flex gap-2 px-1 pb-1"
              onSubmit={(e) => {
                e.preventDefault();
                save();
              }}
            >
              <input
                className={input}
                autoFocus
                maxLength={40}
                placeholder="Scene name"
                aria-label="Scene name"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <button type="submit" className={btnPrimary} disabled={!name.trim()}>
                Save
              </button>
            </form>
          ) : (
            <>
              <button
                type="button"
                role="menuitem"
                className={row}
                onClick={() => {
                  setEditor({ scene: null });
                }}
              >
                New scene{'\u2026'}
              </button>
              <button
                type="button"
                role="menuitem"
                className={row}
                disabled={onlineCount === 0}
                onClick={() => setNaming(true)}
              >
                Save current lights as scene{'\u2026'}
              </button>
              <button
                type="button"
                role="menuitem"
                className={row}
                onClick={() => {
                  setPatternsOpen(true);
                }}
              >
                Patterns{'\u2026'}
              </button>
            </>
          )}
        </div>
      <SceneEditorDialog
        open={editor !== null}
        scene={editor?.scene ?? null}
        onClose={() => setEditor(null)}
      />
      <PatternsDialog open={patternsOpen} onClose={() => setPatternsOpen(false)} />
    </div>
  );
}
