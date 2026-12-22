import { useState } from 'react';
import type { FC } from 'react';
import { Button, Card } from '../ui';
import { send, useApi } from '../../lib/hooks';
import { openProtected } from '../../lib/api';
import { ProspectLink } from '../shared/ProspectLink';

/** After the sale: the monthly report for this client, and the one private page you can send them. */
export const ClientExtras: FC<{ leadId: number }> = ({ leadId }) => {
  const [report, setReport] = useState<string | null>(null);
  const [portal, setPortal] = useState<{ url: string; reachable_by_prospects: boolean } | null>(null);
  const [error, setError] = useState('');

  const me = useApi<{ permissions: string[] }>('/api/auth/me');
  const may = (p: string) => !!me.data?.permissions.some((x) => x === '*' || x === p);
  const act = async (work: () => Promise<unknown>) => {
    setError('');
    try { await work(); } catch (e) { setError((e as Error).message); }
  };
  const full = portal ? (portal.url.startsWith('http') ? portal.url : `${window.location.origin}${portal.url}`) : '';

  if (!may('pipeline:run')) return null;                  // the read-only tier has nothing to do here
  return (
    <Card>
      <h3 className="text-sm font-semibold text-white mb-2">Client page and monthly report</h3>
      <div className="flex flex-wrap items-center gap-2">
        <Button small onClick={() => act(async () => { const r = await send<{ html_filename: string }>(`/api/clients/${leadId}/monthly-report`, 'POST'); setReport(r.html_filename); })}>Make monthly report</Button>
        {report && <Button small onClick={() => act(() => openProtected(`/api/reports/view/${report}`))}>Open report</Button>}
        {may('outreach:dispatch') && <>
          <Button small onClick={() => act(async () => setPortal(await send(`/api/clients/${leadId}/portal-link`, 'POST')))}>New client page link</Button>
          <Button small onClick={() => act(async () => { await send(`/api/clients/${leadId}/portal-link`, 'DELETE'); setPortal(null); })}>Withdraw client page</Button>
        </>}
      </div>
      {report && <div className="mt-2"><ProspectLink key={report} filename={report} /></div>}
      {portal && (
        <p role="status" className="text-xs text-slate-300 break-all mt-2">
          <a className="text-indigo-300 hover:underline" href={full} target="_blank" rel="noopener noreferrer">{full}</a> (90 days; replaces any earlier link)
          {!portal.reachable_by_prospects && <span className="block text-amber-300">Only this computer or network can open it until the app is hosted.</span>}
        </p>
      )}
      {error && <p role="alert" className="text-xs text-rose-300 mt-2">{error}</p>}
    </Card>
  );
};
