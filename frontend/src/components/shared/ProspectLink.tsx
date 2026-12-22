import { useState } from 'react';
import type { FC } from 'react';
import { Link2 } from 'lucide-react';
import { Button } from '../ui';
import { send } from '../../lib/hooks';

interface Share { url: string; path: string; expires_at: string; reachable_by_prospects: boolean }

/** Makes the link a prospect can open without signing in, and copies it. */
export const ProspectLink: FC<{ filename: string }> = ({ filename }) => {
  const [share, setShare] = useState<Share | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const make = async () => {
    setBusy(true); setError('');
    try {
      const s = await send<Share>('/api/reports/share', 'POST', { filename });
      setShare(s);
      const full = s.url.startsWith('http') ? s.url : `${window.location.origin}${s.url}`;
      try { await navigator.clipboard.writeText(full); setCopied(true); } catch { setCopied(false); }
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  const full = share ? (share.url.startsWith('http') ? share.url : `${window.location.origin}${share.url}`) : '';
  return (
    <div className="text-xs space-y-1">
      <Button small onClick={make} disabled={busy}><Link2 className="h-3.5 w-3.5" />Prospect link</Button>
      {share && (
        <p role="status" className="text-slate-300 break-all">
          {copied ? 'Copied: ' : ''}<a className="text-indigo-300 hover:underline" href={full} target="_blank" rel="noopener noreferrer">{full}</a> (works for 30 days)
          {!share.reachable_by_prospects && <span className="block text-amber-300">Only this computer or network can open it until the app is hosted and its public address is set.</span>}
        </p>
      )}
      {error && <p role="alert" className="text-rose-300">{error}</p>}
    </div>
  );
};
