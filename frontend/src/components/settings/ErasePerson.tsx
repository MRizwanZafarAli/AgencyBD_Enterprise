import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Button, Card, field } from '../ui';
import { send } from '../../lib/hooks';

/** For a "delete my data" request. Permanent, so it needs a ticked box. */
export const ErasePerson: FC = () => {
  const [email, setEmail] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setNote(''); setError('');
    try {
      const r = await send<{ erased: Record<string, number> }>('/api/compliance/erase', 'POST', { email, confirm });
      setNote(`Erased: ${Object.entries(r.erased).map(([k, n]) => `${n} ${k.replace('_', ' ')}`).join(', ')}. This address will not be emailed again.`);
      setEmail(''); setConfirm(false);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <Card>
      <h3 className="text-sm font-semibold text-white">Erase a person</h3>
      <p className="text-xs text-slate-400 mb-2">Permanently deletes their contact details, messages and drafts, and blocks future email to them. It cannot be undone.</p>
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
        <input className={`${field} !w-64`} type="email" aria-label="Email address to erase" placeholder="person@company.com" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label className="text-xs text-slate-300 flex items-center gap-1.5"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />I understand this is permanent</label>
        <Button small type="submit" disabled={!confirm || !email}>Erase</Button>
      </form>
      {note && <p role="status" className="text-xs text-emerald-300 mt-2">{note}</p>}
      {error && <p role="alert" className="text-xs text-rose-300 mt-2">{error}</p>}
    </Card>
  );
};
