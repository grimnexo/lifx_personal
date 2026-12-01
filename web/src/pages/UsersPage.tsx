import { useEffect, useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth, type User } from '../auth';
import { api } from '../api';
import { ACCENTS, PALETTES, SCHEMES, LAYOUTS, CONTRASTS, TEXT_SIZES, MOTIONS, DEFAULT_APPEARANCE } from '../theme';
import { PageTitle, Field, btnPrimary, btnDanger, btnSmall, card, input, grid } from '../components/ui';

type Form = Omit<User, 'id' | 'hasPin'> & { password: string; clearPin: boolean };
const blank: Form = { ...DEFAULT_APPEARANCE, username: '', name: '', role: 'member', password: '', clearPin: false, showIps: false, hour24: true };
const preferences = [
  ['theme', 'Theme', SCHEMES], ['accent', 'Accent', ACCENTS], ['palette', 'Palette', PALETTES],
  ['layout', 'Navigation', LAYOUTS], ['contrast', 'Contrast', CONTRASTS],
  ['textSize', 'Text size', TEXT_SIZES], ['motion', 'Motion', MOTIONS],
] as const;

export function UsersPage() {
  const { user } = useAuth();
  if (user?.role !== 'admin') return <Navigate to="/" replace />;
  return <Management currentId={user.id} />;
}

function Management({ currentId }: { currentId: string }) {
  const [users, setUsers] = useState<User[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [form, setForm] = useState<Form>(blank);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  async function reload() {
    const r = await api<{ users: User[] }>('admin/users', 'GET');
    if (r.users) setUsers(r.users);
    else setError(r.error ?? 'Could not load users.');
  }
  useEffect(() => { void reload(); }, []);
  function choose(u?: User) {
    setSelected(u?.id ?? '');
    setForm(u ? { ...u, password: '', clearPin: false } : { ...blank });
    setError(''); setMsg('');
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setError(''); setMsg('');
    const { password, clearPin, ...rest } = form;
    const r = await api(selected ? 'admin/users/' + selected : 'admin/users', selected ? 'PUT' : 'POST',
      { ...rest, ...(password ? { password } : {}), clearPin });
    setBusy(false);
    if (!r.ok) { setError(r.error ?? 'Could not save account.'); return; }
    setSelected(null); setForm(blank); setMsg('Account saved.'); await reload();
  }
  async function action(u: User, kind: 'delete' | 'revoke') {
    if (busy || !window.confirm(kind === 'delete' ? 'Delete ' + u.username + ' and sign out their devices?' : 'Sign out all devices for ' + u.username + '?')) return;
    setBusy(true); setError(''); setMsg('');
    const r = await api('admin/users/' + u.id + '/' + kind, 'POST');
    setBusy(false);
    if (!r.ok) { setError(r.error ?? 'Action failed.'); return; }
    if (selected === u.id) { setSelected(null); setForm(blank); }
    setMsg(kind === 'delete' ? 'Account deleted.' : 'Sessions revoked.'); await reload();
  }
  return <>
    <PageTitle title="User Management" subtitle="Create household accounts, manage preferences and revoke access.">
      <button className={btnPrimary} disabled={busy} onClick={() => choose()}>Add user</button>
    </PageTitle>
    {error && <p role="alert" className="text-danger">{error}</p>}
    {msg && <p role="status" className="text-ok">{msg}</p>}
    <div className={grid + ' mt-6'}>
      {users.map((u) => <section key={u.id} className={card}>
        <h2 className="font-semibold">{u.name}</h2>
        <p className="text-mut">@{u.username} · {u.role === 'admin' ? 'Administrator' : 'Member'}{u.id === currentId ? ' · You' : ''}</p>
        {u.id !== currentId && <div className="flex flex-wrap gap-2">
          <button className={btnSmall} disabled={busy} onClick={() => choose(u)}>Edit</button>
          <button className={btnSmall} disabled={busy} onClick={() => void action(u, 'revoke')}>Sign out devices</button>
          <button className={btnDanger} disabled={busy} onClick={() => void action(u, 'delete')}>Delete</button>
        </div>}
      </section>)}
    </div>
    {selected !== null && <form className={card + ' mt-6 max-w-2xl'} onSubmit={save}>
      <h2 className="text-lg font-semibold">{selected ? 'Edit account' : 'Create account'}</h2>
      <Field label="Username"><input className={input} required pattern="[A-Za-z0-9_.-]{3,32}" readOnly={!!selected} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })}/></Field>
      <Field label="Display name"><input className={input} required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}/></Field>
      <Field label="Role"><select className={input} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Form['role'] })}><option value="member">Member</option><option value="admin">Administrator</option></select></Field>
      <Field label={selected ? 'Reset password (optional)' : 'Password (12+ characters)'}><input className={input} type="password" autoComplete="new-password" required={!selected} minLength={12} maxLength={1024} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })}/></Field>
      {selected && <label><input type="checkbox" checked={form.clearPin} onChange={(e) => setForm({ ...form, clearPin: e.target.checked })}/> Remove PIN</label>}
      <details><summary className="cursor-pointer font-medium">Account preferences</summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {preferences.map(([key, label, options]) => <Field key={key} label={label}><select className={input} value={form[key]} onChange={(e) => setForm((old) => ({ ...old, [key]: e.target.value }))}>{options.map((option) => <option key={option} value={option}>{option}</option>)}</select></Field>)}
          <label><input type="checkbox" checked={form.showIps} onChange={(e) => setForm({ ...form, showIps: e.target.checked })}/> Show light IP addresses</label>
          <label><input type="checkbox" checked={form.hour24} onChange={(e) => setForm({ ...form, hour24: e.target.checked })}/> 24-hour time</label>
        </div>
      </details>
      <div className="flex gap-2"><button className={btnPrimary} type="submit" disabled={busy}>Save account</button><button className={btnSmall} type="button" disabled={busy} onClick={() => { setSelected(null); setForm(blank); }}>Cancel</button></div>
    </form>}
  </>;
}
