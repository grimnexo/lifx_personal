import { useEffect, useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth, type User } from '../auth';
import { api } from '../api';
import { DEFAULT_FAVORITES_VIEW, FAVORITES_VIEW_OPTIONS, normalizeFavoritesView } from '../favorites-view';
import { ACCENTS, ACCENT_INFO, PALETTES, PALETTE_INFO, SCHEMES, LAYOUTS, CONTRASTS, TEXT_SIZES, MOTIONS, DEFAULT_APPEARANCE, type Appearance } from '../theme';
import { PageTitle, Field, Modal, Switch, btnPrimary, btnDanger, btnSmall, card, input, grid } from '../components/ui';

import { ServiceAccounts } from '../components/ServiceAccounts';
import { VisualSelect, type VisualOption } from '../components/VisualSelect';

type Form = Omit<User, 'id' | 'hasPin'> & { password: string; clearPin: boolean };
const blank: Form = { ...DEFAULT_APPEARANCE, username: '', name: '', role: 'member', password: '', clearPin: false, showIps: false, hour24: true, favoritesView: DEFAULT_FAVORITES_VIEW };
const paletteColors: Record<Appearance['palette'], [string, string]> = {
  default: ['#f1f4f8', '#0f151c'], paper: ['#f7f1e6', '#1c1812'], mist: ['#e8f0f7', '#0e1624'],
  sage: ['#eef4ee', '#101a14'], dusk: ['#f1eef8', '#15111f'],
};
const labels: Record<string, string> = { auto: 'Follow system', light: 'Light', dark: 'Dark', top: 'Top bar', side: 'Sidebar', system: 'Follow system', reduce: 'Reduced motion' };
const titleCase = (v: string) => labels[v] ?? v.charAt(0).toUpperCase() + v.slice(1);
const preferences: { key: keyof Appearance; label: string; options: VisualOption[] }[] = [
  { key: 'theme', label: 'Color scheme', options: SCHEMES.map((value) => ({ value, label: titleCase(value), colors: value === 'auto' ? ['#ffffff', '#18212b'] : [value === 'light' ? '#ffffff' : '#18212b'] })) },
  { key: 'accent', label: 'Accent color', options: ACCENTS.map((value) => ({ value, label: ACCENT_INFO[value].label, colors: [ACCENT_INFO[value].swatch] })) },
  { key: 'palette', label: 'Background', options: PALETTES.map((value) => ({ value, label: PALETTE_INFO[value], colors: paletteColors[value] })) },
  { key: 'layout', label: 'Desktop navigation', options: LAYOUTS.map((value) => ({ value, label: titleCase(value) })) },
  { key: 'contrast', label: 'Contrast', options: CONTRASTS.map((value) => ({ value, label: titleCase(value) })) },
  { key: 'textSize', label: 'Text size', options: TEXT_SIZES.map((value) => ({ value, label: titleCase(value) })) },
  { key: 'motion', label: 'Motion', options: MOTIONS.map((value) => ({ value, label: titleCase(value) })) },
];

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
  function closeEditor() {
    if (busy) return;
    setSelected(null); setForm({ ...blank }); setError('');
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
    <PageTitle title="User Management" subtitle="Manage household users, service accounts and API credentials.">
      <button className={btnPrimary} disabled={busy} onClick={() => choose()}>Add user</button>
    </PageTitle>
    {selected === null && error && <p role="alert" className="text-danger">{error}</p>}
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
    <ServiceAccounts />
    {selected !== null && <Modal open wide onClose={closeEditor} onCancel={closeEditor} labelledBy="userEditorTitle">
      <form className="grid gap-5" onSubmit={save}>
        <div className="flex items-start justify-between gap-3">
          <div><h2 id="userEditorTitle" className="m-0 text-xl font-semibold">{selected ? 'Edit account' : 'Create account'}</h2>
          <p className="m-0 mt-1 text-sm text-mut">{selected ? 'Manage account details and preferences.' : 'Create a household login and choose its initial preferences.'}</p></div>
          <button type="button" className={btnSmall} disabled={busy} onClick={closeEditor} aria-label="Close account editor">Close</button>
        </div>
        <fieldset disabled={busy} className="grid min-w-0 gap-5 border-0 p-0 md:grid-cols-2">
          <section className="grid content-start gap-3 rounded-xl border border-line p-3 sm:p-4">
            <h3 className="font-semibold">Account details</h3>
            <Field label="Username"><input className={input} autoFocus required pattern="[A-Za-z0-9_.-]{3,32}" autoComplete="off" readOnly={!!selected} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })}/></Field>
            <Field label="Display name"><input className={input} required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}/></Field>
            <VisualSelect label="Role" value={form.role} options={[{value:'member',label:'Member',description:'Control household lights'}, {value:'admin',label:'Administrator',description:'Manage users and shared presets'}]} onChange={(role) => setForm((old) => ({ ...old, role: role as Form['role'] }))} disabled={busy} />
            <Field label={selected ? 'Reset password (optional)' : 'Password (12+ characters)'}><input className={input} type="password" autoComplete="new-password" required={!selected} minLength={12} maxLength={1024} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })}/></Field>
            {selected && <div className="flex items-center justify-between gap-2 text-sm">Remove PIN<Switch small checked={form.clearPin} label="Remove PIN" onChange={(clearPin) => setForm((old) => ({ ...old, clearPin }))}/></div>}
          </section>
          <section className="grid content-start gap-3 rounded-xl border border-line p-3 sm:p-4">
            <h3 className="font-semibold">Account preferences</h3>
            {preferences.map(({ key, label, options }) => <VisualSelect key={key} label={label} value={form[key]} options={options} disabled={busy} onChange={(value) => setForm((old) => ({ ...old, [key]: value }))} />)}
            <VisualSelect label="Favorites view" value={normalizeFavoritesView(form.favoritesView)} options={FAVORITES_VIEW_OPTIONS} disabled={busy} onChange={(value) => setForm((old) => ({ ...old, favoritesView: normalizeFavoritesView(value) }))} />
            <div className="flex items-center justify-between gap-2 text-sm">Show light IP addresses<Switch small checked={form.showIps} label="Show light IP addresses" onChange={(showIps) => setForm((old) => ({ ...old, showIps }))}/></div>
            <div className="flex items-center justify-between gap-2 text-sm">24-hour time<Switch small checked={form.hour24} label="24-hour time" onChange={(hour24) => setForm((old) => ({ ...old, hour24 }))}/></div>
          </section>
        </fieldset>
        {error && <p role="alert" className="m-0 text-sm text-danger">{error}</p>}
        <div className="sticky bottom-0 flex justify-end gap-2 border-t border-line bg-card py-3">
          <button className={btnSmall} type="button" disabled={busy} onClick={closeEditor}>Cancel</button>
          <button className={btnPrimary} type="submit" disabled={busy}>{busy ? 'Saving…' : selected ? 'Save account' : 'Create user'}</button>
        </div>
      </form>
    </Modal>}
  </>;
}
