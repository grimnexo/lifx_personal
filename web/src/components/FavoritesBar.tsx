import { useRef, useState, type ReactNode } from 'react';
import { useApp } from '../context';
import { useAuth } from '../auth';
import { FAVORITES_VIEW_OPTIONS, normalizeFavoritesView, type FavoritesView } from '../favorites-view';
import { VisualSelect } from './VisualSelect';
import { groupColor, lightHex, lightStatus } from '../color';
import { plural } from '../constants';
import type { Favorite } from '../types';
import { Modal, btnPrimary, btnSmall, lnk } from './ui';

const layouts: Record<FavoritesView, { list: string; tile: string; swatch: string; name: string }> = {
  list: { list: 'grid-cols-1 gap-2', tile: 'items-center gap-3 px-4 py-3', swatch: 'size-9', name: 'text-[.95rem]' },
  small: { list: 'grid-cols-[repeat(auto-fit,minmax(min(100%,11rem),1fr))] gap-2.5', tile: 'items-start gap-2.5 p-3', swatch: 'size-8', name: 'text-[.9rem]' },
  large: { list: 'grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] gap-3', tile: 'items-center gap-4 p-4 min-h-24', swatch: 'size-12', name: 'text-[1.05rem]' },
  grid: { list: 'grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] gap-3', tile: 'flex-col items-center justify-center gap-2 p-3 min-h-28 text-center', swatch: 'size-11', name: 'text-[.95rem]' },
};

interface Tile {
  key: string;
  name: string;
  sub: string;
  color: string;
  on: boolean;
  scene?: boolean;
  busy?: boolean;
  toggle: () => void;
}

export function FavoritesBar() {
  const { favorites, lights, groups, scenes, setLight, powerGroup, toggleScene } = useApp();
  const { user, saveAccount } = useAuth();
  const view = normalizeFavoritesView(user?.favoritesView);
  const layout = layouts[view];
  const [savingView, setSavingView] = useState(false);
  const savingViewRef = useRef(false);
  const [viewError, setViewError] = useState('');
  const [editing, setEditing] = useState(false);
  const pendingRef = useRef(new Set<string>());
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  async function changeView(value: string) {
    const next = normalizeFavoritesView(value);
    if (next === view || savingViewRef.current) return;
    savingViewRef.current = true;
    setSavingView(true);
    setViewError('');
    try {
      const r = await saveAccount({ favoritesView: next });
      if (!r.ok) setViewError(r.error ?? 'Could not save favorite layout.');
    } finally {
      savingViewRef.current = false;
      setSavingView(false);
    }
  }

  async function changeScene(id: string, active: boolean) {
    if (pendingRef.current.has(id)) return;
    pendingRef.current.add(id);
    setPending(new Set(pendingRef.current));
    setError(''); setNotice('');
    try {
      const r = await toggleScene(id, active);
      if (!r.ok) setError(r.error ?? 'Could not change scene.');
      else if (r.skipped?.length) setNotice(active ? r.skipped.length + ' light(s) were unavailable for this scene.' : r.skipped.length + ' light(s) are offline and could not be restored. Reconnect them and tap the active favorite again.');
    } finally {
      pendingRef.current.delete(id);
      setPending(new Set(pendingRef.current));
    }
  }

  const tiles: Tile[] = [];
  for (const f of favorites) {
    const t = tileFor(f);
    if (t) tiles.push(t);
  }

  function tileFor(f: Favorite): Tile | null {
    if (f.type === 'light') {
      const l = lights.find((x) => x.mac === f.id);
      if (!l) return null;
      const lit = l.on && l.online;
      return {
        key: 'light:' + l.mac,
        name: l.label,
        sub: lightStatus(l),
        color: lightHex(l),
        on: lit,
        toggle: () => setLight(l.mac, { on: !l.on }, { power: !l.on }),
      };
    }
    if (f.type === 'group') {
      const g = groups.find((x) => x.id === f.id);
      if (!g) return null;
      const members = lights.filter((l) => g.members.includes(l.mac));
      const on = members.some((l) => l.on && l.online);
      return {
        key: 'group:' + g.id,
        name: g.name,
        sub: plural(members.length),
        color: groupColor(g.members, lights) ?? 'var(--line)',
        on,
        toggle: () => powerGroup(g, !on),
      };
    }
    const s = scenes.find((x) => x.id === f.id);
    if (!s) return null;
    const owned = lights.filter((l) => l.scene?.id === s.id);
    const active = owned.length > 0;
    const offline = owned.filter((l) => !l.online).length;
    return {
      key: 'scene:' + s.id,
      name: s.name,
      sub: active ? 'Scene · ' + plural(owned.length) + (offline ? ' · ' + offline + ' offline' : '') : 'Scene',
      color: active ? 'var(--acc)' : 'var(--soft)',
      on: active,
      scene: true,
      busy: pending.has(s.id),
      toggle: () => { void changeScene(s.id, !active); },
    };
  }

  return (
    <section aria-labelledby="fav-head" className="mt-6">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="fav-head" className="m-0 text-[1.05rem] font-semibold">
          Favorites
        </h2>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="w-40 max-w-full">
            <VisualSelect compact label="Favorites view" value={view} options={FAVORITES_VIEW_OPTIONS} disabled={savingView} onChange={(v) => { void changeView(v); }} />
          </div>
          {tiles.length > 0 && <button type="button" className={lnk} onClick={() => setEditing(true)}>Edit favorites</button>}
        </div>
      </div>

      {viewError && <p role="alert" className="mb-3 text-sm text-danger">{viewError}</p>}
      {error && <p role="alert" className="mb-3 text-sm text-danger">{error}</p>}
      {notice && <p role="status" className="mb-3 text-sm text-mut">{notice}</p>}
      {tiles.length === 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius)] border border-line bg-card p-4 shadow-card">
          <span className="text-mut">Pin lights, groups or scenes here for one-tap control.</span>
          <button type="button" className={btnSmall} onClick={() => setEditing(true)}>
            Choose favorites
          </button>
        </div>
      ) : (
        <ul className={`m-0 grid list-none p-0 ${layout.list}`} data-favorites-view={view}>
          {tiles.map((t) => (
            <li key={t.key} className="min-w-0">
              <button
                type="button"
                aria-pressed={t.on}
                aria-busy={t.busy || undefined}
                disabled={t.busy}
                onClick={t.toggle}
                title={t.name}
                className={`flex h-full w-full min-w-0 cursor-pointer rounded-[var(--radius)] border bg-card text-left text-ink shadow-card hover:border-acc focus-visible:outline-2 focus-visible:outline-acc disabled:opacity-60 ${layout.tile} ${t.scene && t.on ? 'border-acc ring-1 ring-acc' : 'border-line'}`}
              >
                <span
                  aria-hidden="true"
                  className={`${layout.swatch} flex-none rounded-full border border-line`}
                  style={{ background: t.color }}
                />
                <span className={`grid w-full min-w-0 gap-0.5 ${view === 'grid' ? '' : 'flex-1'} ${view === 'list' ? 'sm:grid-cols-[minmax(0,1fr)_minmax(0,auto)] sm:items-center sm:gap-4' : ''}`}>
                  <span className={`whitespace-normal [overflow-wrap:anywhere] font-semibold leading-snug ${layout.name}`}>{t.name}</span>
                  <span className={`whitespace-normal [overflow-wrap:anywhere] text-[.8rem] leading-snug text-mut ${view === 'list' ? 'sm:text-right' : ''}`}>
                    {t.busy ? 'Updating…' : t.scene ? (t.on ? 'Active · ' : 'Inactive · ') + t.sub : t.on ? `On \u00b7 ${t.sub}` : `Off \u00b7 ${t.sub}`}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      <FavoritesDialog open={editing} onClose={() => setEditing(false)} />
    </section>
  );
}

function FavoritesDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { favorites, lights, groups, scenes, updateFavorites } = useApp();
  const isFav = (type: Favorite['type'], id: string) => favorites.some((f) => f.type === type && f.id === id);

  function toggle(type: Favorite['type'], id: string, on: boolean) {
    const rest = favorites.filter((f) => !(f.type === type && f.id === id));
    updateFavorites(on ? [...rest, { type, id }] : rest);
  }

  return (
    <Modal open={open} onClose={onClose} labelledBy="favTitle">
      <h2 id="favTitle" className="m-0 mb-1 text-xl font-semibold">
        Favorites
      </h2>
      <p className="m-0 mb-4 text-[.9rem] text-mut">Choose the lights, groups and scenes that appear in your dashboard favorites.</p>
      <div className="grid gap-4">
        <Choices title="Lights">
          {lights.map((l) => (
            <Choice key={l.mac} label={l.label} checked={isFav('light', l.mac)} onChange={(v) => toggle('light', l.mac, v)} />
          ))}
        </Choices>
        <Choices title="Groups">
          {groups.map((g) => (
            <Choice key={g.id} label={g.name} checked={isFav('group', g.id)} onChange={(v) => toggle('group', g.id, v)} />
          ))}
        </Choices>
        <Choices title="Scenes">
          {scenes.map((s) => (
            <Choice key={s.id} label={s.name} checked={isFav('scene', s.id)} onChange={(v) => toggle('scene', s.id, v)} />
          ))}
        </Choices>
      </div>
      <div className="mt-5 flex justify-end">
        <button type="button" className={btnPrimary} onClick={onClose}>
          Done
        </button>
      </div>
    </Modal>
  );
}

function Choices({ title, children }: { title: string; children: ReactNode }) {
  const empty = Array.isArray(children) ? children.length === 0 : !children;
  return (
    <fieldset className="grid gap-2 rounded-xl border border-line p-3">
      <legend className="px-1.5 font-semibold">{title}</legend>
      {empty ? (
        <p className="m-0 text-[.85rem] text-mut">None yet.</p>
      ) : (
        <div className="grid gap-1.5 sm:grid-cols-2">{children}</div>
      )}
    </fieldset>
  );
}

function Choice({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-[.9rem]">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}
