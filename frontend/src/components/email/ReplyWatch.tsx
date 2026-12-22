import { useCallback, useEffect, useState } from 'react';
import type { FC } from 'react';
import { Badge, Button, Card, field } from '../ui';
import { apiErrorMessage, apiFetch } from '../../lib/api';

interface Box { id: number; email: string; enabled: boolean; has_password: boolean; imap_host: string; last_checked_at: string | null; error: string }

/** Turns automatic reply reading on per mailbox, so follow-ups stop as soon as someone answers. */
export const ReplyWatch: FC<{ onChecked: () => void }> = ({ onChecked }) => {
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [hosts, setHosts] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');

  const call = useCallback(async (path: string, body?: unknown) => {
    const res = await apiFetch(path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(apiErrorMessage(res.status, data));
    return data;
  }, []);
  const load = useCallback(() => call('/api/email/inbox/watch').then((d) => setBoxes(d.mailboxes)).catch((e) => setNote((e as Error).message)), [call]);
  useEffect(() => { void load(); }, [load]);

  const run = async (work: () => Promise<string>) => {
    setBusy(true); setNote('');
    try { setNote(await work()); } catch (e) { setNote((e as Error).message); }
    await load();
    setBusy(false);
  };

  const toggle = (b: Box) => run(async () => {
    await call(`/api/email/inbox/watch/${b.id}`, { enabled: !b.enabled, imap_host: hosts[b.id] ?? b.imap_host });
    return b.enabled ? `Stopped reading ${b.email}.` : `Reading replies for ${b.email}. The first check looks back 14 days.`;
  });
  const checkNow = () => run(async () => {
    const d = await call('/api/email/inbox/watch/check', {});
    const results = d.results as { reply: number; bounce: number; error: string }[];
    onChecked();
    const failed = results.find((r) => r.error);
    if (failed) return failed.error;
    return `${results.reduce((n, r) => n + (r.reply || 0), 0)} new replies, ${results.reduce((n, r) => n + (r.bounce || 0), 0)} bounces.`;
  });

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">Automatic reply reading</h3>
          <p className="text-xs text-slate-400">Follow-ups stop when someone answers. Only mail from people you emailed is saved, and nothing in your mailbox is changed.</p>
        </div>
        {boxes.some((b) => b.enabled) && <Button small onClick={checkNow} disabled={busy}>Check replies now</Button>}
      </div>
      {boxes.length === 0 && <p className="text-xs text-slate-500 mt-2">Add a sending mailbox first.</p>}
      <ul className="mt-2 divide-y divide-slate-800">
        {boxes.map((b) => (
          <li key={b.id} className="py-2 flex flex-wrap items-center gap-2 text-xs">
            <span className="flex-1 min-w-[10rem] text-slate-200">{b.email}</span>
            <Badge tone={b.error ? 'warn' : b.enabled ? 'good' : 'neutral'}>{b.error ? 'Problem' : b.enabled ? 'On' : 'Off'}</Badge>
            {!b.enabled && b.has_password && (
              <input className={`${field} !w-48`} aria-label={`Incoming mail server for ${b.email}`} value={hosts[b.id] ?? b.imap_host} onChange={(e) => setHosts({ ...hosts, [b.id]: e.target.value })} />
            )}
            {b.has_password
              ? <Button small onClick={() => toggle(b)} disabled={busy} aria-label={`${b.enabled ? 'Turn off' : 'Turn on'} reply reading for ${b.email}`}>{b.enabled ? 'Turn off' : 'Turn on'}</Button>
              : <span className="text-slate-500">Add its password first</span>}
            {b.enabled && <span className="w-full text-slate-500">{b.error || (b.last_checked_at ? `Last checked ${new Date(`${b.last_checked_at.replace(' ', 'T')}Z`).toLocaleString()}` : 'Not checked yet')}</span>}
          </li>
        ))}
      </ul>
      {note && <p role="status" className="text-xs text-slate-300 mt-2">{note}</p>}
    </Card>
  );
};
