import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Badge, Button, Card, Select, field } from '../ui';
import { send, useApi } from '../../lib/hooks';

interface Account { id: number; username?: string; name: string; role: string; active: boolean; second_step?: boolean; last_sign_in_at?: string | null }
interface Data { accounts: Account[]; me: Account | null; tier_sign_in: boolean; can_manage: boolean }
interface Team { people: { name: string; sent: number; people: number; replied: number; clients: number; won: number }[] }

const ROLES = [{ value: 'super_admin', label: 'Super admin' }, { value: 'growth_lead', label: 'Growth lead' }, { value: 'sdr_rep', label: 'Sales rep' }, { value: 'auditor', label: 'Auditor' }];
const roleName = (r: string) => ROLES.find((x) => x.value === r)?.label ?? r;

/** One account per person, a second sign-in step, and each person's results. */
export const AccountsPanel: FC = () => {
  const data = useApi<Data>('/api/accounts');
  const team = useApi<Team>('/api/analytics/team');
  const [form, setForm] = useState({ username: '', name: '', role: 'sdr_rep', password: '' });
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState('');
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

      <Card>
        <h3 className="text-sm font-semibold text-white mb-1">Your second sign-in step</h3>
        {d && !d.me && <p className="text-xs text-slate-400">You are signed in with a shared tier password. Sign in with your own account to set this up.</p>}
        {d?.me?.second_step && <p className="text-xs text-slate-300"><Badge tone="good">On</Badge> A code from your authenticator app is asked at every sign-in.</p>}
        {d?.me && !d.me.second_step && !setup && <Button small onClick={() => act(async () => setSetup(await send('/api/auth/me/second-step', 'POST')))}>Turn on</Button>}
        {setup && !d?.me?.second_step && (
          <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void act(async () => { await send('/api/auth/me/second-step/confirm', 'POST', { code }); setSetup(null); setCode(''); }, 'Second step is on.'); }}>
            <p className="text-xs text-slate-300">In your authenticator app, add an account and type this key: <code className="font-mono break-all">{setup.secret}</code>. On a phone you can also <a className="text-indigo-300 underline" href={setup.uri}>open it in the app</a>.</p>
            <div className="flex gap-2"><input className={`${field} !w-40`} aria-label="Code from your app" inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} /><Button small type="submit">Confirm</Button></div>
          </form>
        )}
      </Card>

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

      {team.data && team.data.people.length > 0 && (
        <Card>
          <h3 className="text-sm font-semibold text-white mb-2">Results per person</h3>
          <div className="overflow-x-auto"><table className="w-full text-xs text-left">
            <thead className="text-slate-400"><tr><th className="py-1 font-medium">Name</th><th className="px-2 font-medium">Emails</th><th className="px-2 font-medium">People</th><th className="px-2 font-medium">Replied</th><th className="px-2 font-medium">Clients owned</th><th className="pl-2 font-medium">Won</th></tr></thead>
            <tbody className="divide-y divide-slate-800">{team.data.people.map((p) => (
              <tr key={p.name}><td className="py-1.5 text-slate-200">{p.name}</td><td className="px-2 tabular">{p.sent}</td><td className="px-2 tabular">{p.people}</td><td className="px-2 tabular">{p.replied}</td><td className="px-2 tabular">{p.clients}</td><td className="pl-2 tabular">{p.won}</td></tr>
            ))}</tbody>
          </table></div>
        </Card>
      )}
    </div>
  );
};
