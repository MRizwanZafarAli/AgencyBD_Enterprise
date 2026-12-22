import type { FC } from 'react';
import { Badge, Card } from '../ui';
import { useApi } from '../../lib/hooks';

interface Row { name: string; sent: number; replied: number; won: number; reply_rate: number; enough: boolean }
interface Data { by_message: Row[]; by_lead_source: Row[]; enough: number }

const Table: FC<{ title: string; rows: Row[] }> = ({ title, rows }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-xs text-left">
      <thead className="text-slate-400"><tr><th className="py-1 pr-2 font-medium">{title}</th><th className="px-2 font-medium">People</th><th className="px-2 font-medium">Replied</th><th className="px-2 font-medium">Won</th><th className="pl-2 font-medium">Reply rate</th></tr></thead>
      <tbody className="divide-y divide-slate-800">
        {rows.slice(0, 12).map((r) => (
          <tr key={r.name}>
            <td className="py-1.5 pr-2 text-slate-200">{r.name}</td><td className="px-2 tabular">{r.sent}</td><td className="px-2 tabular">{r.replied}</td><td className="px-2 tabular">{r.won}</td>
            <td className="pl-2 tabular">{r.reply_rate}% {!r.enough && <Badge>too few to judge</Badge>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

/** Which messages and which kinds of lead get answers. */
export const WhatWorks: FC = () => {
  const d = useApi<Data>('/api/analytics/what-works');
  return (
    <Card>
      <h3 className="text-sm font-semibold text-white">What works</h3>
      {d.error && <p role="alert" className="text-xs text-rose-300">{String(d.error)}</p>}
      {d.data && d.data.by_message.length === 0 && <p className="text-xs text-slate-500">Appears after your first emails are sent. A rate needs about {d.data.enough} people before it means much.</p>}
      {d.data && d.data.by_message.length > 0 && <div className="space-y-4 mt-2"><Table title="Message" rows={d.data.by_message} /><Table title="Where the lead came from" rows={d.data.by_lead_source} /></div>}
    </Card>
  );
};
