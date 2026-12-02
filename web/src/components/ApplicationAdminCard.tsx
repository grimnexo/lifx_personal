import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth';
import { useApp } from '../context';
import { api } from '../api';
import { Field, btnPrimary, btnSmall, card, input } from './ui';

export function ApplicationAdminCard() {
  const { user } = useAuth();
  if (user?.role !== 'admin') return null;
  return <AdminForm />;
}

function AdminForm() {
  const { settings, refresh } = useApp();
  const [title, setTitle] = useState(settings.page_title || 'LIFX Personal');
  const [enabled, setEnabled] = useState(!!settings.external_api_enabled);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  async function save() {
    setBusy(true); setMessage('');
    const r = await api<{ service_accounts: number }>('admin/application', 'PUT', { page_title: title, external_api_enabled: enabled });
    if (r.ok) {
      await refresh();
      setMessage(enabled && !r.service_accounts ? 'Saved. Create a service account and issue an API token in User Management.' : 'Application settings saved.');
    } else setMessage(r.error ?? 'Could not save application settings.');
    setBusy(false);
  }
  return <section className={card} aria-label="Server application settings">
    <h2 className="text-lg font-semibold">Server application settings</h2>
    <p className="text-mut text-sm">Administrator settings shared across devices.</p>
    <Field label="Browser tab title"><input className={input} maxLength={80} value={title} onChange={e => setTitle(e.target.value)} /></Field>
    <label className="flex items-center gap-2"><input type="checkbox" checked={enabled} onChange={e => setEnabled(e.target.checked)} /> Enable external API</label>
    <p className="text-mut text-sm">Requires a scoped service account token. The web UI works independently of this setting. <Link to="/users">Manage service accounts</Link> · <Link to="/help">API setup and examples</Link></p>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={btnSmall} onClick={() => setTitle('LIFX Personal')}>Reset title</button>
      <button type="button" className={btnPrimary} disabled={busy || !title.trim()} onClick={() => void save()}>{busy ? 'Saving…' : 'Save application settings'}</button>
    </div>
    <p role="status" className="text-sm">{message}</p>
  </section>;
}
