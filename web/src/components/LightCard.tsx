import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth';
import { useApp } from '../context';
import { useDisplay } from '../display';
import { hueSat, lightHex, lightStatus, lightActivity } from '../color';
import { FX, STROBE_WARN } from '../constants';
import type { FxKind, Light, GlobalPreset } from '../types';
import { btnSmall, card, kelvin, labelRow, lnk, seg, stLine, Switch, titleBtn } from './ui';
import { FxOptionsFields, fxOptions, noFxSettings, strobeSeconds } from './FxOptionsFields';
import type { FxSettings } from './FxOptionsFields';

export function LightCard({ light: l }: { light: Light }) {
  const { isOpen, toggleOpen, setLight, startEffect, stopEffect, stopLights, stopScene, ask, globalPresets, applyGlobalPreset } = useApp();
  const { showIps } = useDisplay();
  const { user } = useAuth();
  const [presetOpen, setPresetOpen] = useState(false);
  const [applying, setApplying] = useState(false);
  const [presetError, setPresetError] = useState('');
  const [funOpen, setFunOpen] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [stopError, setStopError] = useState('');
  const [fxSettings, setFxSettings] = useState<FxSettings>(noFxSettings);
  const open = isOpen('l:' + l.mac);
  const col = l.s > 0;
  const c = lightHex(l);

  async function apply(p: GlobalPreset) {
    if (applying || !l.online) return;
    setApplying(true); setPresetError('');
    try {
      const r = await applyGlobalPreset(l.mac, p.id);
      if (!r.ok) setPresetError(r.error ?? 'Could not apply preset.');
      else setPresetOpen(false);
    } finally { setApplying(false); }
  }

  async function restoreScene() {
    if (!l.scene || stopping) return;
    setStopping(true);
    setStopError('');
    try {
      const r = await stopScene(l.mac, l.scene.id);
      if (!r.ok) setStopError(r.error ?? 'Could not restore this light.');
    } finally {
      setStopping(false);
    }
  }

  const setFx = (k: FxKind, on: boolean) => {
    if (!on) return stopEffect(l.mac, [l.mac]);
    const go = () => startEffect(l.mac, [l.mac], k, fxOptions(k, fxSettings));
    if (k === 'strobe') ask(`${STROBE_WARN} It stops by itself after ${strobeSeconds(fxSettings)} seconds.`, 'Yes, start strobe', go);
    else go();
  };

  return (
    <article
      className={`${card} border-t-[5px] ${l.online ? '' : 'opacity-50'}`}
      style={{ borderTopColor: c, boxShadow: l.on ? `0 -8px 28px -14px ${c}` : undefined }}
    >
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2.5">
        <h3 className="min-w-0 text-[1.05rem] font-semibold">
          <button className={titleBtn} aria-expanded={open} onClick={() => toggleOpen('l:' + l.mac)}>
            {open ? '▾' : '▸'} {l.label}
          </button>
        </h3>
        <Switch checked={l.on} onChange={(on) => setLight(l.mac, { on }, { power: on })} label={`Power for ${l.label}`} />
        <p className={stLine}>{lightStatus(l, false)}</p>
        {showIps && <p className="whitespace-nowrap text-right text-[.8rem] tabular-nums text-ipc">{l.ip}</p>}
      </div>

      {l.online && (l.scene || l.fx === 'pattern') && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2">
          <span className="min-w-0 flex-1 break-words text-[.8rem] text-mut">{lightActivity(l) || 'Pattern active'}</span>
          {l.scene ? (
            <button type="button" className={btnSmall} disabled={stopping} onClick={() => void restoreScene()} title="Restore the settings from before this scene">
              {stopping ? 'Restoring…' : 'Stop scene'}
            </button>
          ) : (
            <button type="button" className={btnSmall} onClick={() => stopLights([l.mac])}>Stop pattern</button>
          )}
        </div>
      )}
      {stopError && <p role="alert" className="m-0 text-[.8rem] text-danger">{stopError}</p>}

      {(globalPresets.length > 0 || user?.role === 'admin') && (
        <div className="grid gap-2">
          <button type="button" className={btnSmall + ' justify-self-start'} aria-expanded={presetOpen} onClick={() => setPresetOpen(!presetOpen)}>Presets {presetOpen ? '▾' : '▸'}</button>
          {presetOpen && <div className="grid gap-2 rounded-lg border border-line p-2">
            {globalPresets.length === 0 && <p className="m-0 text-[.8rem] text-mut">No global presets configured.</p>}
            {globalPresets.map((p) => <button key={p.id} type="button" disabled={!l.online || applying} className={btnSmall + ' justify-start text-left'} onClick={() => void apply(p)}>
              <span className="size-4 flex-none rounded-full border border-line" style={{ background: lightHex(p) }} />
              <span className="min-w-0 flex-1 break-words">{p.name}</span>
              <span className="text-mut">{p.b === null ? '' : p.b + '%'}</span>
            </button>)}
            {user?.role === 'admin' && <Link to="/global-presets" className="text-[.8rem] text-acc">Manage global presets</Link>}
          </div>}
          {presetError && <p role="alert" className="m-0 text-[.8rem] text-danger">{presetError}</p>}
        </div>
      )}

      {open && (
        <>
          <div className="flex overflow-hidden rounded-full border border-line">
            <button className={seg(col)} onClick={() => setLight(l.mac, { s: 100 }, { s: 100, h: l.h })}>
              Color
            </button>
            <button className={seg(!col)} onClick={() => setLight(l.mac, { s: 0 }, { s: 0, k: l.k })}>
              White
            </button>
          </div>

          {col ? (
            <input
              type="color"
              aria-label="Color"
              value={lightHex(l)}
              className="h-[42px] w-full cursor-pointer rounded-lg border border-line bg-transparent p-0.5"
              onChange={(e) => {
                const [h, s] = hueSat(e.target.value);
                setLight(l.mac, { h, s: s || 1 }, { h, s: s || 1 });
              }}
            />
          ) : (
            <>
              <label className={labelRow}>
                Warmth<output>{l.k} K</output>
              </label>
              <input
                type="range"
                className={kelvin}
                min={1500}
                max={9000}
                step={50}
                value={l.k}
                aria-label="Kelvin"
                onChange={(e) => {
                  const k = +e.target.value;
                  setLight(l.mac, { k, s: 0 }, { k, s: 0 });
                }}
              />
            </>
          )}

          <label className={labelRow}>
            Brightness<output>{l.b}%</output>
          </label>
          <input
            type="range"
            className="w-full accent-acc"
            min={0}
            max={100}
            value={l.b}
            aria-label="Brightness"
            onChange={(e) => {
              const b = +e.target.value;
              setLight(l.mac, { b }, { b });
            }}
          />

          <div className="grid justify-items-start gap-1.5">
            <button className={lnk} aria-expanded={funOpen} onClick={() => setFunOpen(!funOpen)}>
              Fun {funOpen ? '▾' : '▸'}
            </button>
            {funOpen && (
              <span className="flex flex-wrap gap-x-3.5 gap-y-1.5">
                {FX.map(([k, n]) => (
                  <span key={k} className="flex items-center gap-1.5 text-[.8rem] text-mut">
                    <span>{n}</span>
                    <Switch small checked={l.fx === k} onChange={(on) => setFx(k, on)} label={`${n} for ${l.label}`} />
                  </span>
                ))}
              </span>
            )}
            {funOpen && <FxOptionsFields value={fxSettings} onChange={setFxSettings} />}
          </div>
        </>
      )}
    </article>
  );
}
