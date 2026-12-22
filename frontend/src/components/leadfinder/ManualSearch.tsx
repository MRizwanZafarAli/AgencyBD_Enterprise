import { useState } from 'react';
import type { FC } from 'react';
import { ExternalLink } from 'lucide-react';
import { Button, Card, field } from '../ui';
import { ErrorBanner } from '../shared/ErrorBanner';
import { useApi } from '../../lib/hooks';
import { apiFetch, apiErrorMessage } from '../../lib/api';

interface Place { region: string; label: string; url: string; note: string }
interface Link { label: string; url: string; note: string }

/** Places you search yourself: LinkedIn search links and official sites that publish no feed we may read. */
export const ManualSearch: FC = () => {
  const places = useApi<{ places: Place[] }>('/api/leadfinder/places');
  const [x, setX] = useState({ role: '', industry: '', location: '' });
  const [links, setLinks] = useState<Link[]>([]);
  const [error, setError] = useState('');

  const findLinks = async () => {
    setError('');
    const res = await apiFetch(`/api/leadfinder/xray?${new URLSearchParams(x)}`);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) setError(apiErrorMessage(res.status, body));
    else setLinks((body as { links: Link[] }).links);
  };

  return (
    <>
      <Card>
        <h2 className="text-sm font-semibold text-white mb-1">Find people on LinkedIn</h2>
        <p className="text-xs text-slate-400 mb-3">Builds search links that you open yourself, in your own browser. Nothing is read from LinkedIn for you, so your account stays safe.</p>
        <ErrorBanner message={error} />
        <form className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]" onSubmit={(e) => { e.preventDefault(); findLinks(); }}>
          <input className={field} aria-label="Who (job title)" required placeholder="Who: owner, practice manager" value={x.role} onChange={(e) => setX({ ...x, role: e.target.value })} />
          <input className={field} aria-label="Industry" placeholder="Industry: dental" value={x.industry} onChange={(e) => setX({ ...x, industry: e.target.value })} />
          <input className={field} aria-label="Place" placeholder="Place: Dublin" value={x.location} onChange={(e) => setX({ ...x, location: e.target.value })} />
          <Button variant="primary" type="submit">Make links</Button>
        </form>
        {links.length > 0 && (
          <ul className="mt-3 space-y-2">
            {links.map((l) => (
              <li key={l.url}>
                <a href={l.url} target="_blank" rel="noopener noreferrer" className="text-sm text-indigo-400 hover:underline inline-flex items-center gap-1">{l.label}<ExternalLink className="h-3 w-3" aria-hidden="true" /></a>
                <span className="block text-xs text-slate-400">{l.note}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card>
        <h2 className="text-sm font-semibold text-white mb-1">Where else to look</h2>
        <p className="text-xs text-slate-400 mb-3">Official places that publish no feed we may read. You open and search them yourself; the app never scrapes them.</p>
        <ul className="space-y-2">
          {(places.data?.places ?? []).map((p) => (
            <li key={p.url}>
              <span className="text-xs text-slate-500 mr-2">{p.region}</span>
              <a href={p.url} target="_blank" rel="noopener noreferrer" className="text-sm text-indigo-400 hover:underline inline-flex items-center gap-1">{p.label}<ExternalLink className="h-3 w-3" aria-hidden="true" /></a>
              <span className="block text-xs text-slate-400">{p.note}</span>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
};
