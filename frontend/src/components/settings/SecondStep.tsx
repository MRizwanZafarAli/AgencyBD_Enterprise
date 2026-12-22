import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Badge, Button, Card, field } from '../ui';
import { send, useApi } from '../../lib/hooks';

/** Each person turns on their own authenticator code. Works for every tier. */
export const SecondStep: FC = () => {
  const data = useApi<{ me: { second_step?: boolean } | null }>('/api/accounts');
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const me = data.data?.me;

  const act = async (work: () => Promise<void>) => {
    setError('');
    try { await work(); } catch (e) { setError((e as Error).message); }
  };
  const confirm = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      await send('/api/auth/me/second-step/confirm', 'POST', { code });
      setSetup(null); setCode(''); setNote('Second step is on.'); data.reload();
    });
  };

  return (
    <Card>
      <h3 className="text-sm font-semibold text-white mb-1">Your second sign-in step</h3>
      {error && <p role="alert" className="text-xs text-rose-300 mb-1">{error}</p>}
      {note && <p role="status" className="text-xs text-emerald-300 mb-1">{note}</p>}
      {data.data && !me && <p className="text-xs text-slate-400">You are signed in with a shared tier password. Sign in with your own account to set this up.</p>}
      {me?.second_step && <p className="text-xs text-slate-300"><Badge tone="good">On</Badge> A code from your authenticator app is asked at every sign-in.</p>}
      {me && !me.second_step && !setup && <Button small onClick={() => act(async () => setSetup(await send('/api/auth/me/second-step', 'POST')))}>Turn on</Button>}
      {setup && !me?.second_step && (
        <form className="space-y-2" onSubmit={confirm}>
          <p className="text-xs text-slate-300">In your authenticator app, add an account and type this key: <code className="font-mono break-all">{setup.secret}</code>. On a phone you can also <a className="text-indigo-300 underline" href={setup.uri}>open it in the app</a>.</p>
          <div className="flex gap-2"><input className={`${field} !w-40`} aria-label="Code from your app" inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} /><Button small type="submit">Confirm</Button></div>
        </form>
      )}
    </Card>
  );
};
