import type { FC } from 'react';
import { Card } from '../ui';
import { useApi } from '../../lib/hooks';

interface Data { errors: { source: string; kind: string; message: string; seen: number; last_at: string }[]; ignored_since_start: { where: string; kind: string; seen: number }[] }

export const ErrorLog: FC = () => {
  const d = useApi<Data>('/api/system/errors');
  if (!d.data) return null;                       // tiers without system access see nothing here
  return (
    <Card>
      <h3 className="text-sm font-semibold text-white mb-1">App errors</h3>
      {d.data.errors.length === 0 && <p className="text-xs text-slate-500">No errors recorded.</p>}
      <ul className="divide-y divide-slate-800">
        {d.data.errors.map((e) => (
          <li key={`${e.source}-${e.kind}`} className="py-2 text-xs"><span className="text-slate-100">{e.message}</span><span className="block text-slate-500">{e.source} {e.kind} · {e.seen} time{e.seen === 1 ? '' : 's'} · last {e.last_at} UTC</span></li>
        ))}
      </ul>
      {d.data.ignored_since_start.length > 0 && (
        <details className="mt-2 text-xs text-slate-400"><summary>Errors survived since the last start</summary>
          <ul>{d.data.ignored_since_start.map((i) => <li key={`${i.where}-${i.kind}`}>{i.where}: {i.kind} × {i.seen}</li>)}</ul>
        </details>
      )}
    </Card>
  );
};
