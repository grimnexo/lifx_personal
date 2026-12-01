import { useEffect, useState } from 'react';
import { useApp } from '../context';
import { reorderSubset } from '../order';
import type { Group, Preset } from '../types';
import { btnPrimary, btnSmall, Sortable } from './ui';
import { PresetEditorDialog } from './PresetEditorDialog';

export function PresetPanel({ g }: { g: Group }) {
  const { updateGroups, applyPreset, ask } = useApp();
  const presets = g.presets ?? [];
  const [showHidden, setShowHidden] = useState(false);
  const visible = presets.filter((p) => showHidden || !p.hidden);
  const [editor, setEditor] = useState<{ preset: Preset | null } | null>(null);
  const [menu, setMenu] = useState<string | null>(null);

  useEffect(() => {
    if (!menu) return;
    const onClick = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest('[data-menu]')) setMenu(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenu(null);
    };
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('click', onClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [menu]);

  const edit = (fn: (ps: Preset[]) => Preset[]) =>
    updateGroups((gs) => gs.map((x) => (x.id === g.id ? { ...x, presets: fn(x.presets ?? []) } : x)));

  const duplicate = (p: Preset) => {
    const i = presets.indexOf(p);
    const copy: Preset = { id: 'p' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10), name: p.name + '_COPY', lights: structuredClone(p.lights) };
    edit((ps) => [...ps.slice(0, i + 1), copy, ...ps.slice(i + 1)]);
  };

  const remove = (p: Preset) =>
    ask(`Delete the preset \u201c${p.name}\u201d? This can\u2019t be undone.`, 'Yes, delete', () =>
      edit((ps) => ps.filter((x) => x.id !== p.id)),
    );

  return (
    <div className="grid gap-3 border-t border-line pt-3">
      {presets.length === 0 && <p className="text-mut">No presets yet. Create a preset and configure its lights directly.</p>}
      <Sortable
        ids={visible.map((p) => p.id)}
        onCommit={(ids) => edit((ps) => reorderSubset(ps, ids))}
        className="grid"
      >
        {(id, grip, dragging) => {
          const p = presets.find((x) => x.id === id);
          if (!p) return null;
          return (
            <div className={`grid gap-2 border-b border-line py-2 ${dragging ? 'rounded-xl bg-bg ring-2 ring-acc' : ''}`}>
              <div className="flex items-center gap-2">
                {grip(
                  'flex w-3.5 flex-none cursor-grab items-center justify-center self-stretch rounded before:h-[18px] before:w-[2px] before:border-x-2 before:border-solid before:border-mut before:content-[\'\'] hover:before:border-acc',
                  p.name,
                )}
                <button
                  className={`${btnPrimary} flex min-w-0 flex-1 justify-between gap-2 px-4 py-2 text-left font-semibold`}
                  title="Apply preset"
                  onClick={() => applyPreset(g, p)}
                >
                  <span className="truncate">{p.name}{p.hidden ? ' (hidden)' : ''}</span>
                  <span aria-hidden="true">{'\u25b8'}</span>
                </button>
                <div className="relative flex-none" data-menu>
                  <button
                    className={`${btnSmall} px-2.5`}
                    aria-haspopup="menu"
                    aria-expanded={menu === p.id}
                    aria-label={`Options for ${p.name}`}
                    onClick={() => setMenu(menu === p.id ? null : p.id)}
                  >
                    {'\u{1F354}'}
                  </button>
                  {menu === p.id && (
                    <div
                      role="menu"
                      className="absolute top-[calc(100%+6px)] right-0 z-10 min-w-[150px] overflow-hidden rounded-xl border border-line bg-card shadow-lg"
                    >
                      <MenuItem onClick={() => { setMenu(null); setEditor({ preset: p }); }}>Edit Preset</MenuItem>
                      <MenuItem onClick={() => { setMenu(null); duplicate(p); }}>Duplicate Preset</MenuItem>
                      <MenuItem onClick={() => { setMenu(null); remove(p); }}>Delete Preset</MenuItem>
                    </div>
                  )}
                </div>
              </div>

            </div>
          );
        }}
      </Sortable>
      <div className="flex justify-between gap-2">
        <button className={btnSmall} disabled={!g.members.length} onClick={() => setEditor({ preset: null })}>+ New preset</button>
        <button className={btnSmall} aria-pressed={showHidden} onClick={() => setShowHidden(!showHidden)}>{showHidden ? 'Hide hidden presets' : 'Show hidden presets'}</button>
      </div>
      {editor && <PresetEditorDialog group={g} preset={editor.preset} onClose={() => setEditor(null)} />}
    </div>
  );
}

function MenuItem({ onClick, children }: { onClick: () => void; children: string }) {
  return (
    <button
      role="menuitem"
      onClick={onClick}
      className="block w-full cursor-pointer whitespace-nowrap border-0 px-4 py-2.5 text-left hover:bg-bg"
    >
      {children}
    </button>
  );
}
