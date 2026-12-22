import type { FC } from 'react';
import { Card } from '../ui';
import { useApi } from '../../lib/hooks';

interface Team { people: { name: string; sent: number; people: number; replied: number; clients: number; won: number }[] }

/** Results per named account. Hidden until accounts exist, and from tiers without access to figures (which are never asked). */
export const TeamResults: FC = () => {
  const me = useApi<{ permissions: string[] }>('/api/auth/me');
  return me.data?.permissions.some((p) => p === '*' || p === 'metrics:read') ? <Table /> : null;
};

const Table: FC = () => {
  const team = useApi<Team>('/api/analytics/team');
  if (!team.data?.people.length) return null;
  return (
    <Card>
      <h3 className="text-sm font-semibold text-white mb-2">Results per person</h3>
      <div className="overflow-x-auto"><table className="w-full text-xs text-left">
        <thead className="text-slate-400"><tr><th className="py-1 font-medium">Name</th><th className="px-2 font-medium">Emails</th><th className="px-2 font-medium">People</th><th className="px-2 font-medium">Replied</th><th className="px-2 font-medium">Clients owned</th><th className="pl-2 font-medium">Won</th></tr></thead>
        <tbody className="divide-y divide-slate-800">{team.data.people.map((p) => (
          <tr key={p.name}><td className="py-1.5 text-slate-200">{p.name}</td><td className="px-2 tabular">{p.sent}</td><td className="px-2 tabular">{p.people}</td><td className="px-2 tabular">{p.replied}</td><td className="px-2 tabular">{p.clients}</td><td className="pl-2 tabular">{p.won}</td></tr>
        ))}</tbody>
      </table></div>
    </Card>
  );
};
