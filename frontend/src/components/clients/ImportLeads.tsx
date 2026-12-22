import { useRef, useState } from 'react';
import type { FC, ChangeEvent } from 'react';
import { Upload } from 'lucide-react';
import { Button } from '../ui';
import { send } from '../../lib/hooks';

interface Result { created: number; already_there: number; contacts_added: number; skipped: { line: number; reason: string }[] }

/** Adds a list saved from a spreadsheet as CSV, and says exactly which lines were left out. */
export const ImportLeads: FC<{ onDone: () => void }> = ({ onDone }) => {
  const input = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const pick = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setError(''); setResult(null); setBusy(true);
    try {
      if (file.size > 1_000_000) throw new Error('The file is larger than 1 MB. Split it into smaller files.');
      setResult(await send<Result>('/api/leads/import', 'POST', { csv_text: await file.text() }));
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  };

  return (
    <>
      <input ref={input} type="file" accept=".csv,text/csv" className="hidden" aria-label="CSV file of leads" onChange={pick} />
      <Button small disabled={busy} onClick={() => input.current?.click()} title="Headings: Company, Website, and optionally Email, Contact, Phone, Notes">
        <Upload className="h-3.5 w-3.5" />Import CSV
      </Button>
      {error && <span role="alert" className="text-xs text-rose-300">{error}</span>}
      {result && (
        <span role="status" className="text-xs text-slate-300">
          {result.created} added, {result.already_there} already there, {result.contacts_added} contacts
          {result.skipped.length > 0 && <span className="text-amber-300" title={result.skipped.map((s) => `Line ${s.line}: ${s.reason}`).join('\n')}>. Line {result.skipped.slice(0, 3).map((s) => `${s.line} (${s.reason})`).join(', ')}{result.skipped.length > 3 ? ` and ${result.skipped.length - 3} more` : ''}</span>}
        </span>
      )}
    </>
  );
};
