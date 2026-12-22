import { useState } from 'react';
import type { FC } from 'react';
import { Select } from '../ui';
import { send, useApi } from '../../lib/hooks';

interface Accounts { accounts: { id: number; name: string; active: boolean }[] }

/** Who is working on this client, so two people do not chase the same one. Hidden until named accounts exist. */
export const Owner: FC<{ leadId: number }> = ({ leadId }) => {
  const people = useApi<Accounts>('/api/accounts');
  const owner = useApi<{ owner_user_id: number | null }>(`/api/clients/${leadId}/owner`);
  const [error, setError] = useState('');
  const active = (people.data?.accounts ?? []).filter((a) => a.active);
  if (active.length === 0) return null;

  const change = async (value: string) => {
    setError('');
    try { await send(`/api/clients/${leadId}/owner`, 'PUT', { user_id: value ? Number(value) : null }); owner.reload(); } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
      <span>Owner</span>
      <div className="w-44"><Select small aria-label="Client owner" value={String(owner.data?.owner_user_id ?? '')} onChange={change} options={[{ value: '', label: 'Nobody yet' }, ...active.map((a) => ({ value: String(a.id), label: a.name }))]} /></div>
      {error && <span role="alert" className="text-rose-300">{error}</span>}
    </div>
  );
};
