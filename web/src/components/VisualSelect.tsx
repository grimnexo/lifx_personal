import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { input } from './ui';

export interface VisualOption {
  value: string;
  label: string;
  description?: string;
  colors?: readonly string[];
}

function Swatches({ colors }: { colors?: readonly string[] }) {
  if (!colors?.length) return null;
  return <span aria-hidden="true" className="flex size-5 shrink-0 overflow-hidden rounded-full border border-line">
    {colors.map((color, i) => <span key={i} className="flex-1" style={{ background: color }}/>)}
  </span>;
}

export function VisualSelect({ label, value, options, onChange, disabled = false, compact = false }: {
  label: string; value: string; options: VisualOption[]; onChange: (value: string) => void; disabled?: boolean; compact?: boolean;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const selected = options.find((o) => o.value === value) ?? options[0];
  const shown = open && !disabled;

  function close(focus = false) {
    setOpen(false);
    if (focus) trigger.current?.focus();
  }
  function show(index = Math.max(0, options.findIndex((o) => o.value === value))) {
    if (disabled || !options.length) return;
    setActive(index);
    setOpen(true);
  }
  function pick(index: number) {
    if (disabled || !options[index]) return;
    onChange(options[index].value);
    close(true);
  }
  useEffect(() => {
    if (!shown) return;
    list.current?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [shown]);
  useEffect(() => {
    if (shown) list.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [active, shown]);

  function keys(e: KeyboardEvent<HTMLDivElement>) {
    if (!shown) return;
    if (e.key === 'Escape') {
      e.preventDefault(); e.stopPropagation(); close(true); return;
    }
    if (e.key === 'Tab') { close(true); return; }
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(active); return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      setActive((i) => e.key === 'Home' ? 0 : e.key === 'End' ? options.length - 1 : (i + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length);
    } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const match = options.findIndex((o) => o.label.toLowerCase().startsWith(e.key.toLowerCase()));
      if (match >= 0) { e.preventDefault(); setActive(match); }
    }
  }

  return <div ref={root} className="relative grid gap-1.5" onBlur={(e) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node)) setOpen(false);
  }}>
    <span id={id + '-label'} className={compact ? 'sr-only' : 'text-[.9rem] font-medium'}>{label}</span>
    <button ref={trigger} type="button" disabled={disabled} aria-labelledby={id + '-label ' + id + '-value'} aria-haspopup="listbox" aria-expanded={shown} aria-controls={shown ? id + '-list' : undefined}
      className={input + ' flex items-center gap-2 text-left hover:border-acc disabled:opacity-50' + (compact ? ' !py-1.5 text-[.85rem]' : '')}
      onClick={() => shown ? close() : show()} onKeyDown={(e) => {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); show(); }
      }}>
      <Swatches colors={selected?.colors}/><span id={id + '-value'} className="min-w-0 flex-1 truncate">{selected?.label ?? 'Choose'}</span>
      <span aria-hidden="true" className="text-mut">{shown ? '▴' : '▾'}</span>
    </button>
    {shown && <div ref={list} id={id + '-list'} role="listbox" aria-labelledby={id + '-label'} aria-activedescendant={id + '-option-' + active} tabIndex={-1} onKeyDown={keys}
      className={`z-20 grid max-h-56 gap-0.5 overflow-y-auto rounded-[var(--radius)] border border-line bg-card p-1.5 shadow-card outline-none ${compact ? 'absolute right-0 top-full mt-1 w-[min(240px,80vw)]' : 'relative'}`}>
      {options.map((option, i) => <div key={option.value} id={id + '-option-' + i} role="option" aria-selected={option.value === value} data-active={i === active}
        onPointerMove={() => setActive(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(i)}
        className={'flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-[.9rem] ' + (i === active ? 'bg-soft text-ink' : 'text-ink')}>
        <Swatches colors={option.colors}/><span className="grid min-w-0 flex-1"><span>{option.label}</span>{option.description && <small className="text-mut">{option.description}</small>}</span>
        {option.value === value && <span aria-hidden="true" className="font-semibold text-acc">✓</span>}
      </div>)}
    </div>}
  </div>;
}
