import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Badge, Button, Card, Select, field } from '../ui';
import { send, useApi } from '../../lib/hooks';
import { SecondStep } from './SecondStep';
import { TeamResults } from './TeamResults';

interface Account { id: number; username?: string; name: string; role: string; active: boolean; second_step?: boolean; last_sign_in_at?: string | null }
interface Data { accounts: Account[]; me: Account | null; tier_sign_in: boolean; can_manage: boolean }

const ROLES = [{ value: 'super_admin', label: 'Super admin' }, { value: 'growth_lead', label: 'Growth lead' }, { value: 'sdr_rep', label: 'Sales rep' }, { value: 'auditor', label: 'Auditor' }];
const roleName = (r: string) => ROLES.find((x) => x.value === r)?.label ?? r;

/** One account per person, a second sign-in step, and each person's results. */
export const AccountsPanel: FC = () => {
  const data = useApi<Data>('/api/accounts');
  const [form, setForm] = useState({ username: '', name: '', role: 'sdr_rep', password: '' });
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const d = data.data;

  const act = async (work: () => Promise<unknown>, done = '') => {
    setError(''); setNote('');
    try { await work(); setNote(done); data.reload(); } catch (e) { setError((e as Error).message); }
  };
  const create = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => { await send('/api/accounts', 'POST', form); setForm({ ...form, username: '', name: '', password: '' }); }, 'Account created.');
  };

  return (
    <div className="space-y-4">
      {(error || data.error) && <p role="alert" className="text-xs text-rose-300">{error || String(data.error)}</p>}
      {note && <p role="status" className="text-xs text-emerald-300">{note}</p>}

      <SecondStep />

      {d?.can_manage && (
        <Card>
          <h3 className="text-sm font-semibold text-white mb-2">People</h3>
          <ul className="divide-y divide-slate-800 mb-3">
            {d.accounts.map((a) => (
              <li key={a.id} className="py-2 flex flex-wrap items-center gap-2 text-xs">
                <span className="flex-1 min-w-[10rem] text-slate-100">{a.name} <span className="text-slate-500">{a.username}</span></span>
                <Badge>{roleName(a.role)}</Badge>
                <Badge tone={a.second_step ? 'good' : 'warn'}>{a.second_step ? 'Second step on' : 'No second step'}</Badge>
                {!a.active && <Badge tone="warn">Switched off</Badge>}
                <Button small aria-label={`${a.active ? 'Switch off' : 'Switch on'} ${a.name}`} onClick={() => act(() => send(`/api/accounts/${a.id}`, 'POST', { active: !a.active }))}>{a.active ? 'Switch off' : 'Switch on'}</Button>
                {a.second_step && <Button small aria-label={`Reset second step for ${a.name}`} onClick={() => act(() => send(`/api/accounts/${a.id}`, 'POST', { reset_second_step: true }), 'Second step reset.')}>Reset second step</Button>}
              </li>
            ))}
          </ul>
          <form onSubmit={create} className="grid gap-2 sm:grid-cols-[1fr_1fr_9rem_1fr_auto]">
            <input className={field} aria-label="New username" placeholder="Username" required autoComplete="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
            <input className={field} aria-label="Person's name" placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <Select aria-label="Account tier" value={form.role} onChange={(role) => setForm({ ...form, role })} options={ROLES} />
            <input className={field} aria-label="First password" type="password" autoComplete="new-password" placeholder="First password (12+)" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            <Button small type="submit">Create</Button>
          </form>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-300">
            <span>Shared tier passwords are <strong>{d.tier_sign_in ? 'on' : 'off'}</strong>.</span>
            <Button small onClick={() => act(() => send('/api/accounts/tier-sign-in', 'POST', { enabled: !d.tier_sign_in }))}>{d.tier_sign_in ? 'Turn off shared passwords' : 'Turn on shared passwords'}</Button>
          </div>
        </Card>
      )}

      <TeamResults />
    </div>
  );
};
