import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Badge, Button, Card, field } from '../ui';
import { send, useApi } from '../../lib/hooks';
import { openProtected } from '../../lib/api';

interface Meeting { id: number; lead_id: number; starts_at: string; title: string; status: string; source: string; company_name: string }

/** On Today: what is coming up. On a client page: that client's meetings, with a form to add one. */
export const Meetings: FC<{ leadId?: number; onOpenClient?: (id: number) => void }> = ({ leadId, onOpenClient }) => {
  const list = useApi<{ meetings: Meeting[] }>(leadId ? `/api/meetings?lead_id=${leadId}` : '/api/meetings');
  const [title, setTitle] = useState('');
  const [when, setWhen] = useState('');
  const [error, setError] = useState('');
  const rows = list.data?.meetings ?? [];
  if (!leadId && rows.length === 0) return null;

  const act = async (work: () => Promise<unknown>) => {
    setError('');
    try { await work(); list.reload(); } catch (e) { setError((e as Error).message); }
  };
  const add = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => { await send('/api/meetings', 'POST', { lead_id: leadId, title, starts_at: new Date(when).toISOString() }); setTitle(''); setWhen(''); });
  };

  return (
    <Card>
      <h3 className="text-sm font-semibold text-white">{leadId ? 'Meetings' : 'Upcoming meetings'}</h3>
      <ul className="divide-y divide-slate-800 my-2">
        {rows.map((m) => (
          <li key={m.id} className="py-2 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-slate-100">{m.starts_at?.endsWith('Z') ? new Date(m.starts_at).toLocaleString() : m.starts_at}</span>
            <span className="flex-1 min-w-[8rem] truncate text-slate-400">{m.title || 'Meeting'}</span>
            {!leadId && <button type="button" className="text-indigo-300 hover:underline" onClick={() => onOpenClient?.(m.lead_id)}>{m.company_name}</button>}
            {m.status === 'cancelled' ? <Badge tone="warn">cancelled</Badge> : (
              <>
                <Button small onClick={() => act(() => openProtected(`/api/meetings/${m.id}/invite.ics`))} aria-label={`Calendar file for ${m.title || 'meeting'}`}>Calendar file</Button>
                {leadId && <Button small onClick={() => act(() => send(`/api/meetings/${m.id}/cancel`, 'POST'))} aria-label={`Cancel ${m.title || 'meeting'}`}>Cancel</Button>}
              </>
            )}
          </li>
        ))}
      </ul>
      {leadId !== undefined && (
        <form onSubmit={add} className="flex flex-wrap gap-2">
          <input className={`${field} flex-1 min-w-[10rem]`} aria-label="Meeting title" placeholder="What is the meeting?" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <input className={`${field} !w-auto`} aria-label="Meeting time" type="datetime-local" required value={when} onChange={(e) => setWhen(e.target.value)} />
          <Button small type="submit">Add meeting</Button>
        </form>
      )}
      {error && <p role="alert" className="text-xs text-rose-300 mt-2">{error}</p>}
    </Card>
  );
};
