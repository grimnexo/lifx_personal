import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api';
import { Field, Modal, btnPrimary, btnSmall, btnDanger, card, input } from './ui';

const permissions = [
  ['read', 'Discover lights and configurations'],
  ['lights:control', 'Control individual lights'],
  ['groups:control', 'Control groups'],
  ['all:control', 'Control all lights at once'],
  ['scenes:control', 'Apply scenes'],
  ['patterns:control', 'Start patterns and stop effects'],
  ['presets:apply', 'Apply global presets'],
] as const;
interface Token {
  id: string; label: string; scopes: string[]; created_at: number;
  expires_at: number | null; last_used_at: number | null; revoked_at: number | null;
}
interface Account { id: string; name: string; enabled: boolean; tokens: Token[] }
const date = (value: number | null) => value === null ? 'Never' : new Date(value * 1000).toLocaleString();

export function ServiceAccounts() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [editing, setEditing] = useState<Account | 'new' | null>(null);
  const [issuing, setIssuing] = useState<Account | null>(null);
  const [name, setName] = useState('');
  const [label, setLabel] = useState('');
  const [scopes, setScopes] = useState<string[]>(['read']);
  const [days, setDays] = useState('90');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  async function reload() {
    const r = await api<{ accounts: Account[] }>('admin/service-accounts', 'GET');
    if (r.accounts) setAccounts(r.accounts);
    else setError(r.error ?? 'Could not load service accounts.');
  }
  useEffect(() => { void reload(); }, []);
  async function run(path: string, method: 'POST' | 'PUT', body?: unknown) {
    if (busy) return false;
    setBusy(true); setError('');
    const r = await api<{ token: string }>('admin/service-accounts' + path, method, body);
    if (!r.ok) setError(r.error ?? 'Request failed.');
    else {
      if (r.token) { setSecret(r.token); setCopied(false); }
      await reload();
    }
    setBusy(false);
    return r.ok;
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!editing) return;
    if (await run(editing === 'new' ? '' : '/' + editing.id, editing === 'new' ? 'POST' : 'PUT',
      editing === 'new' ? { name: name.trim() } : { name: name.trim(), enabled: editing.enabled })) setEditing(null);
  }
  async function issue(e: FormEvent) {
    e.preventDefault();
    if (issuing && await run('/' + issuing.id + '/tokens', 'POST', { label: label.trim(), scopes, expires_in_days: days === 'never' ? null : Number(days) })) setIssuing(null);
  }
  return <section className="mt-8 grid gap-4" aria-label="Service accounts">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><h2 className="text-xl font-semibold">Service accounts</h2><p className="text-mut text-sm">Non-human identities for scripts, AI agents and integrations. No browser login.</p></div>
      <button className={btnPrimary} disabled={busy} onClick={() => { setName(''); setEditing('new'); setError(''); }}>Add service account</button>
    </div>
    {!editing && !issuing && error && <p role="alert" className="text-danger">{error}</p>}
    {!accounts.length && <p className="text-mut">No service accounts yet.</p>}
    {accounts.map(a => <article key={a.id} className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2"><div><h3 className="font-semibold">{a.name}</h3><p className="text-mut text-sm">{a.enabled ? 'Enabled' : 'Disabled'} · {a.tokens.filter(t => !t.revoked_at && (t.expires_at === null || t.expires_at > Date.now() / 1000)).length} valid tokens</p></div>
      <div className="flex flex-wrap gap-2">
        <button className={btnSmall} disabled={busy} onClick={() => { setName(a.name); setEditing(a); setError(''); }}>Edit</button>
        <button className={btnSmall} disabled={busy} onClick={() => void run('/' + a.id, 'PUT', { name: a.name, enabled: !a.enabled })}>{a.enabled ? 'Disable' : 'Enable'}</button>
        <button className={btnPrimary} disabled={busy || !a.enabled} onClick={() => { setIssuing(a); setLabel(''); setScopes(['read']); setDays('90'); setError(''); }}>Issue token</button>
        <button className={btnDanger} disabled={busy} onClick={() => { if (window.confirm('Delete this service account and revoke every token?')) void run('/' + a.id + '/delete', 'POST'); }}>Delete</button>
      </div></div>
      {a.tokens.map(t => <div key={t.id} className="grid gap-1 border-t border-line pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2"><strong>{t.label}</strong><span className="text-sm text-mut">{t.revoked_at ? 'Revoked' : t.expires_at !== null && t.expires_at <= Date.now() / 1000 ? 'Expired' : a.enabled ? 'Valid' : 'Suspended'}</span>
          {!t.revoked_at && <button className={btnDanger} disabled={busy} onClick={() => { if (window.confirm('Revoke this token permanently?')) void run('/' + a.id + '/tokens/' + t.id + '/revoke', 'POST'); }}>Revoke</button>}</div>
        <p className="text-sm break-words">{t.scopes.join(' · ')}</p>
        <p className="text-xs text-mut">Created: {date(t.created_at)} · Expires: {t.expires_at === null ? 'No expiry' : date(t.expires_at)} · Last used: {date(t.last_used_at)}</p>
      </div>)}
    </article>)}
    {editing && <Modal open onClose={() => { if (!busy) setEditing(null); }} labelledBy="serviceAccountTitle">
      <form className="grid gap-4" onSubmit={save}><h2 id="serviceAccountTitle" className="text-xl font-semibold">{editing === 'new' ? 'Create service account' : 'Edit service account'}</h2>
      <Field label="Service name"><input autoFocus required maxLength={80} className={input} value={name} onChange={e => setName(e.target.value)} /></Field>
      {error && <p role="alert" className="text-danger">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSmall} disabled={busy} onClick={() => setEditing(null)}>Cancel</button><button className={btnPrimary} disabled={busy || !name.trim()} type="submit">Save account</button></div></form>
    </Modal>}
    {issuing && <Modal open onClose={() => { if (!busy) setIssuing(null); }} labelledBy="serviceTokenTitle">
      <form className="grid gap-4" onSubmit={issue}><h2 id="serviceTokenTitle" className="text-xl font-semibold">Issue API token</h2><p className="text-mut">{issuing.name}</p>
      <Field label="Token label"><input required maxLength={80} className={input} value={label} onChange={e => setLabel(e.target.value)} /></Field>
      <Field label="Expiration"><select className={input} value={days} onChange={e => setDays(e.target.value)}><option value="30">30 days</option><option value="90">90 days (recommended)</option><option value="365">1 year</option><option value="never">No expiry</option></select></Field>
      <fieldset className="grid gap-2"><legend>Permissions</legend>{permissions.map(([scope, title]) => <label key={scope} className="flex items-center gap-2"><input type="checkbox" checked={scopes.includes(scope)} onChange={e => setScopes(old => e.target.checked ? [...old, scope] : old.filter(s => s !== scope))} />{title}</label>)}</fieldset>
      {error && <p role="alert" className="text-danger">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSmall} disabled={busy} onClick={() => setIssuing(null)}>Cancel</button><button type="submit" className={btnPrimary} disabled={busy || !scopes.length || !label.trim()}>Generate token</button></div></form>
    </Modal>}
    {secret && <Modal open onClose={() => setSecret('')} labelledBy="newTokenTitle"><div className="grid gap-3"><h2 id="newTokenTitle" className="text-xl font-semibold">Your new API token</h2><p>Copy this secret now. It will not be shown again.</p><input readOnly className={input} value={secret} onFocus={e => e.target.select()} /><div className="flex flex-wrap gap-2"><button className={btnPrimary} onClick={() => { void navigator.clipboard.writeText(secret).then(() => setCopied(true)).catch(() => setCopied(false)); }}>{copied ? 'Copied' : 'Copy token'}</button><button className={btnSmall} onClick={() => setSecret('')}>Done</button></div></div></Modal>}
  </section>;
}
