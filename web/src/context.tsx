import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api } from './api';
import { reorderSubset } from './order';
import { subscribeLights } from './events';
import type {
  ApiResult,
  AppState,
  Diag,
  Favorite,
  FxKind,
  FxOptions,
  Group,
  GlobalPreset,
  Light,
  Pattern,
  Preset,
  Scene,
  Schedule,
  SectionKey,
  Settings,
  Sun,
} from './types';

type Body = Record<string, unknown>;

export interface Confirm {
  text: string;
  yes: string;
  run: () => void;
  equal: boolean;
}

export interface ScheduleDraft {
  schedule: Schedule | null;
}

export interface AppCtx {
  lights: Light[];
  groups: Group[];
  schedules: Schedule[];
  scenes: Scene[];
  patterns: Pattern[];
  globalPresets: GlobalPreset[];
  saveGlobalPresets(presets: GlobalPreset[]): Promise<ApiResult>;
  applyGlobalPreset(mac: string, presetId: string): Promise<ApiResult>;
  favorites: Favorite[];
  sun: Sun | null;
  serverTime?: AppState['server_time'];
  settings: Settings;
  version?: string;
  diag?: Diag;
  loaded: boolean;
  live: boolean;
  connError: string | null;
  noLights: boolean;
  isOpen(id: string): boolean;
  toggleOpen(id: string): void;
  setLight(mac: string, local: Partial<Light>, body?: Body): void;
  setGroupLights(g: Group, local: Partial<Light>, body: Body, now?: boolean): void;
  powerGroup(g: Group, on: boolean, transition?: number): void;
  powerAll(on: boolean): void;
  applyToLights(macs: string[], body: Body, local: Partial<Light>): void;
  startEffect(target: string, macs: string[], kind: FxKind, opts?: FxOptions): void;
  stopEffect(target: string, macs: string[]): void;
  startPattern(macs: string[], p: Pattern): void;
  stopLights(macs: string[]): void;
  applyPreset(g: Group, p: Preset): void;
  savePreset(groupId: string, preset: Preset, create: boolean): Promise<ApiResult>;
  recallScene(scene: Scene): void;
  toggleScene(sceneId: string, active: boolean): Promise<ApiResult & { skipped?: string[] }>;
  stopScene(mac: string, sceneId: string): Promise<ApiResult>;
  captureScene(name: string): void;
  updateScenes(scenes: Scene[]): void;
  updatePatterns(patterns: Pattern[]): Promise<ApiResult>;
  updateFavorites(favorites: Favorite[]): void;
  updateGroups(fn: (gs: Group[]) => Group[]): void;
  updateSchedules(fn: (ss: Schedule[]) => Schedule[]): void;
  saveOrder(key: SectionKey, ids: string[]): void;
  saveSettings(patch: Body): Promise<ApiResult>;
  runSchedule(id: string): Promise<ApiResult>;
  stopSchedule(id: string): Promise<ApiResult>;
  refresh(): Promise<void>;
  ask(text: string, yes: string, run: () => void, equal?: boolean): void;
  confirm: Confirm | null;
  closeConfirm(): void;
  draft: ScheduleDraft | null;
  openSchedule(s?: Schedule): void;
  closeSchedule(): void;
}

const Ctx = createContext<AppCtx | null>(null);

export function useApp(): AppCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error('useApp must be used inside AppProvider');
  return c;
}

const DEFAULT_SETTINGS: Settings = {
  broadcast: '255.255.255.255',
  ips: [],
  scan: [],
  poll: 3,
  transition: 0.5,
  light_order: [],
  offline_after: null,
  lat: null,
  lon: null,
  warm_presets: [2000, 2700, 3500, 4000, 5000, 6500],
  favorite_colors: [],
};

const mobileQuery = matchMedia('(max-width:700px), (pointer:coarse)');

export function AppProvider({ children }: { children: ReactNode }) {
  const [data, setData] = useState<AppState>({
    lights: [],
    groups: [],
    schedules: [],
    scenes: [],
    patterns: [],
    global_presets: [],
    favorites: [],
    sun: null,
    settings: DEFAULT_SETTINGS,
  });
  const dataRef = useRef(data);
  dataRef.current = data;
  const [loaded, setLoaded] = useState(false);
  const [live, setLive] = useState(false);
  const liveRef = useRef(false);
  const [connError, setConnError] = useState<string | null>(null);
  const [noLights, setNoLights] = useState(false);
  const [cardOpen, setCardOpen] = useState<Record<string, boolean>>({});
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [draft, setDraft] = useState<ScheduleDraft | null>(null);

  const lastEdit = useRef(0);
  const lastSave = useRef(0);
  const fails = useRef(0);
  const emptySince = useRef(0);
  const queued = useRef(new Map<string, { body: Body; timer?: number }>());

  const markEdit = () => {
    lastEdit.current = Date.now();
  };
  const markSave = () => {
    lastSave.current = Date.now();
  };

  // Lights changed in the last 1.5 s or groups/schedules saved in the last 2.5 s keep the local copy,
  // so polling never snaps a control back to an older value mid-interaction.
  async function refresh() {
    const s = await api<AppState>('state', 'GET');
    if (!s.lights) {
      if (++fails.current >= 2) setConnError(s.error ?? 'Can\u2019t reach the server.');
      return;
    }
    fails.current = 0;
    setConnError(null);
    setLoaded(true);
    const now = Date.now();
    const keepEdits = now - lastEdit.current < 1500;
    const keepSaved = now - lastSave.current < 2500;
    if (s.lights.length) {
      emptySince.current = 0;
      setNoLights(false);
    } else {
      if (!emptySince.current) emptySince.current = now;
      setNoLights(now - emptySince.current > 20000);
    }
    setData((d) => ({
      lights: keepEdits ? d.lights : s.lights ?? [],
      groups: keepSaved ? d.groups : s.groups ?? [],
      schedules: keepSaved ? d.schedules.map((x) => ({ ...x, running: s.schedules?.find((y) => y.id === x.id)?.running ?? null })) : s.schedules ?? [],
      scenes: keepSaved ? d.scenes : s.scenes ?? [],
      patterns: keepSaved ? d.patterns : s.patterns ?? [],
      global_presets: keepSaved ? d.global_presets : s.global_presets ?? [],
      favorites: keepSaved ? d.favorites : s.favorites ?? [],
      sun: s.sun ?? null,
      server_time: s.server_time,
      settings: keepSaved && s.settings ? { ...s.settings, light_order: d.settings.light_order } : s.settings ?? d.settings,
      version: s.version,
      diag: s.diag,
    }));
  }

  useEffect(() => {
    void refresh();
    let tick = 0;
    // Light state arrives over the live stream; the full state poll then runs about every 14 s instead of every 2 s.
    const t = window.setInterval(() => {
      tick += 1;
      if (!liveRef.current || dataRef.current.schedules.some((s) => s.running) || tick % 7 === 0) void refresh();
    }, 2000);
    const onVisible = () => {
      if (!document.hidden) void refresh();
    };
    const onOnline = () => void refresh();
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('online', onOnline);
    return () => {
      clearInterval(t);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('online', onOnline);
    };
  }, []);

  useEffect(() => {
    // A scene can change while an optimistic manual edit is settling. SSE
    // only emits changes, so a dropped final snapshot must trigger a refresh.
    let timer: number | undefined;
    function recover() {
      window.clearTimeout(timer);
      const remaining = 1500 - (Date.now() - lastEdit.current);
      if (remaining > 0) {
        timer = window.setTimeout(recover, remaining + 20);
      } else {
        timer = undefined;
        void refresh();
      }
    }
    const unsubscribe = subscribeLights(
      (lights) => {
        fails.current = 0;
        setConnError(null);
        if (Date.now() - lastEdit.current < 1500) {
          recover();
          return;
        }
        window.clearTimeout(timer);
        timer = undefined;
        setData((d) => ({ ...d, lights }));
      },
      (on) => {
        liveRef.current = on;
        setLive(on);
      },
    );
    return () => { unsubscribe(); window.clearTimeout(timer); };
  }, []);

  // Sends for the same key within 90 ms are merged into one request
  function queue(key: string, path: string, body: Body, now = false) {
    const q = queued.current.get(key) ?? { body: {} };
    queued.current.set(key, q);
    Object.assign(q.body, body);
    if (now) {
      clearTimeout(q.timer);
      queued.current.delete(key);
      void api(path, 'POST', q.body);
      return;
    }
    if (q.timer === undefined) {
      q.timer = window.setTimeout(() => {
        queued.current.delete(key);
        void api(path, 'POST', q.body);
      }, 90);
    }
  }

  function updateLights(pick: (l: Light) => boolean, patch: Partial<Light>) {
    setData((d) => ({ ...d, lights: d.lights.map((l) => (pick(l) ? { ...l, ...patch } : l)) }));
  }

  function setFx(macs: string[], k: FxKind | 'pattern' | null) {
    setData((d) => ({
      ...d,
      lights: d.lights.map((l) => {
        if (!macs.includes(l.mac)) return l;
        if (k && l.on && l.online) return { ...l, fx: k, scene: null, pattern: null };
        return !k && l.fx ? { ...l, fx: null, scene: null, pattern: null } : l;
      }),
    }));
  }

  function setLight(mac: string, local: Partial<Light>, body: Body = {}) {
    markEdit();
    const sends = Object.keys(body).length > 0;
    updateLights((l) => l.mac === mac, sends ? { ...local, fx: null, scene: null, pattern: null } : local);
    if (sends) queue('light:' + mac, 'light/' + mac, body);
  }

  function setGroupLights(g: Group, local: Partial<Light>, body: Body, now = false) {
    markEdit();
    updateLights((l) => g.members.includes(l.mac), { ...local, fx: null, scene: null, pattern: null });
    queue('group:' + g.id, 'group/' + g.id, body, now);
  }

  function powerGroup(g: Group, on: boolean, transition?: number) {
    markEdit();
    updateLights((l) => g.members.includes(l.mac), { on, fx: null, scene: null, pattern: null });
    void api('group/' + g.id, 'POST', transition === undefined ? { power: on } : { power: on, transition });
  }

  function powerAll(on: boolean) {
    markEdit();
    setData((d) => ({ ...d, lights: d.lights.map((l) => ({ ...l, on, fx: null, scene: null, pattern: null })) }));
    void api('all', 'POST', { power: on });
  }

  function applyToLights(macs: string[], body: Body, local: Partial<Light>) {
    if (macs.length === 0) return;
    markEdit();
    updateLights((l) => macs.includes(l.mac), { ...local, fx: null, scene: null, pattern: null });
    void api('all', 'POST', { ...body, macs });
  }

  function startEffect(target: string, macs: string[], kind: FxKind, opts: FxOptions = {}) {
    void api('effect/' + target, 'POST', { effect: kind, ...opts });
    setFx(macs, kind);
  }

  function stopEffect(target: string, macs: string[]) {
    void api('effect/' + target, 'POST', { effect: 'stop' });
    setFx(macs, null);
  }

  async function syncLightCommand(path: string, body?: Body): Promise<ApiResult & { skipped?: string[] }> {
    const r = await api<{ lights: Light[]; skipped: string[] }>(path, 'POST', body);
    if (r.ok && r.lights) {
      const states = new Map(r.lights.map((l) => [l.mac, l]));
      setData((d) => ({ ...d, lights: d.lights.map((l) => states.get(l.mac) ?? l) }));
    }
    return r;
  }

  async function applyGlobalPreset(mac: string, presetId: string): Promise<ApiResult> {
    return syncLightCommand('light/' + mac + '/global-preset/' + presetId);
  }

  async function saveGlobalPresets(presets: GlobalPreset[]): Promise<ApiResult> {
    const r = await api<{ global_presets: GlobalPreset[] }>('admin/global-presets', 'PUT',
      { presets, expected: dataRef.current.global_presets });
    if (r.ok && r.global_presets) {
      const next = r.global_presets;
      markSave();
      dataRef.current = { ...dataRef.current, global_presets: next };
      setData((d) => ({ ...d, global_presets: next }));
    } else {
      void refresh();
    }
    return r;
  }

  function startPattern(macs: string[], p: Pattern) {
    void syncLightCommand('pattern/' + p.id + '/apply', { lights: macs }).then((r) => {
      if (!r.ok) setConnError(r.error ?? 'Could not start pattern.');
    });
  }

  function stopLights(macs: string[]) {
    void syncLightCommand('stop-lights', { lights: macs }).then((r) => {
      if (!r.ok) setConnError(r.error ?? 'Could not stop pattern.');
    });
  }

  function applyPreset(g: Group, p: Preset) {
    const entries = Object.entries(p.lights).filter(([m]) => g.members.includes(m));
    markEdit();
    setData((d) => ({
      ...d,
      lights: d.lights.map((l) => {
        const c = p.lights[l.mac];
        return c && g.members.includes(l.mac) ? { ...l, on: c.on, h: c.h, s: c.s, b: c.b, k: c.k, fx: null, scene: null, pattern: null } : l;
      }),
    }));
    void Promise.all(
      entries.map(([m, c]) => api('light/' + m, 'POST', { h: c.h, s: c.s, b: c.b, k: c.k, power: c.on })),
    );
  }

  async function savePreset(groupId: string, preset: Preset, create: boolean): Promise<ApiResult> {
    const r = await api<{ group: Group }>('group/' + groupId + '/presets/' + preset.id, 'PUT', { ...preset, create });
    if (r.ok && r.group) {
      const group = r.group;
      markSave();
      dataRef.current = { ...dataRef.current, groups: dataRef.current.groups.map((g) => g.id === groupId ? group : g) };
      setData((d) => ({ ...d, groups: d.groups.map((g) => g.id === groupId ? group : g) }));
    }
    return r;
  }

  function updateGroups(fn: (gs: Group[]) => Group[]) {
    const groups = fn(dataRef.current.groups);
    dataRef.current = { ...dataRef.current, groups };
    markSave();
    setData((d) => ({ ...d, groups }));
    void api('groups', 'PUT', { groups });
  }

  function recallScene(scene: Scene) {
    void syncLightCommand('scene/' + scene.id + '/apply').then((r) => {
      if (!r.ok) setConnError(r.error ?? 'Could not apply scene.');
    });
  }

  async function toggleScene(sceneId: string, active: boolean) {
    const r = await syncLightCommand('scene/' + sceneId + '/toggle', { active });
    if (!r.ok) void refresh();
    return r;
  }

  async function stopScene(mac: string, sceneId: string): Promise<ApiResult> {
    const r = await syncLightCommand('light/' + mac + '/scene/stop', { sceneId });
    if (!r.ok) void refresh();
    return r;
  }

  function captureScene(name: string) {
    const lights = Object.fromEntries(
      dataRef.current.lights
        .filter((l) => l.online)
        .map((l) => [l.mac, { on: l.on, h: l.h, s: l.s, b: l.b, k: l.k }]),
    );
    const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
    updateScenes([...dataRef.current.scenes, { id, name, lights, patterns: [] }]);
  }

  function updateScenes(scenes: Scene[]) {
    dataRef.current = { ...dataRef.current, scenes };
    markSave();
    setData((d) => ({ ...d, scenes }));
    void api('scenes', 'PUT', { scenes });
  }

  async function updatePatterns(patterns: Pattern[]): Promise<ApiResult> {
    const r = await api<{ patterns: Pattern[] }>('patterns', 'PUT', { patterns, expected: dataRef.current.patterns });
    if (r.ok && r.patterns) {
      const next = r.patterns;
      markSave();
      dataRef.current = { ...dataRef.current, patterns: next };
      setData((d) => ({ ...d, patterns: next }));
    } else {
      void refresh();
    }
    return r;
  }

  function updateFavorites(favorites: Favorite[]) {
    dataRef.current = { ...dataRef.current, favorites };
    markSave();
    setData((d) => ({ ...d, favorites }));
    void api('favorites', 'PUT', { favorites });
  }

  function updateSchedules(fn: (ss: Schedule[]) => Schedule[]) {
    const schedules = fn(dataRef.current.schedules);
    dataRef.current = { ...dataRef.current, schedules };
    markSave();
    setData((d) => ({ ...d, schedules }));
    void api('schedules', 'PUT', { schedules: schedules.map((s) => ({ ...s, next: undefined, running: undefined })) });
    window.setTimeout(() => void refresh(), 2700);
  }

  function saveOrder(key: SectionKey, ids: string[]) {
    if (key === 'groups') {
      updateGroups((gs) => reorderSubset(gs, ids));
    } else if (key === 'schedules') {
      updateSchedules((ss) => {
        const byId = new Map(ss.map((s) => [s.id, s]));
        return ids.flatMap((id) => byId.get(id) ?? []);
      });
    } else {
      markSave();
      setData((d) => ({ ...d, settings: { ...d.settings, light_order: ids } }));
      void api('settings', 'PUT', { light_order: ids });
    }
  }

  async function saveSettings(patch: Body): Promise<ApiResult> {
    return api('settings', 'PUT', patch);
  }

  async function runSchedule(id: string): Promise<ApiResult> {
    const r = await api('schedule/' + id + '/run');
    if (r.ok) await refresh();
    return r;
  }

  async function stopSchedule(id: string): Promise<ApiResult> {
    const r = await api('schedule/' + id + '/stop');
    await refresh();
    return r;
  }

  function isOpen(id: string) {
    return id in cardOpen ? cardOpen[id] : !mobileQuery.matches;
  }

  function toggleOpen(id: string) {
    setCardOpen((o) => ({ ...o, [id]: !isOpen(id) }));
  }

  const lights = useMemo(() => {
    const ord = data.settings.light_order;
    const idx = (m: string) => {
      const i = ord.indexOf(m);
      return i < 0 ? 1e9 : i;
    };
    return [...data.lights].sort((x, y) => idx(x.mac) - idx(y.mac) || x.label.localeCompare(y.label));
  }, [data.lights, data.settings.light_order]);

  const value: AppCtx = {
    lights,
    groups: data.groups,
    schedules: data.schedules,
    scenes: data.scenes,
    patterns: data.patterns,
    globalPresets: data.global_presets,
    saveGlobalPresets,
    applyGlobalPreset,
    favorites: data.favorites,
    sun: data.sun,
    serverTime: data.server_time,
    settings: data.settings,
    version: data.version,
    diag: data.diag,
    loaded,
    live,
    connError,
    noLights,
    isOpen,
    toggleOpen,
    setLight,
    setGroupLights,
    powerGroup,
    powerAll,
    applyToLights,
    startEffect,
    stopEffect,
    startPattern,
    stopLights,
    applyPreset,
    savePreset,
    recallScene,
    toggleScene,
    stopScene,
    captureScene,
    updateScenes,
    updatePatterns,
    updateFavorites,
    updateGroups,
    updateSchedules,
    saveOrder,
    saveSettings,
    runSchedule,
    stopSchedule,
    refresh,
    ask: (text, yes, run, equal = false) => setConfirm({ text, yes, run, equal }),
    confirm,
    closeConfirm: () => setConfirm(null),
    draft,
    openSchedule: (s) => setDraft({ schedule: s ?? null }),
    closeSchedule: () => setDraft(null),
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
