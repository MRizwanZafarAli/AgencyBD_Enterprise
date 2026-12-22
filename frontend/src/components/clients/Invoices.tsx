import { useState } from 'react';
import type { FC, FormEvent } from 'react';
import { Badge, Button, Card, field } from '../ui';
import { send, useApi } from '../../lib/hooks';

interface Invoice { id: number; number: string; description: string; amount: number; currency: string; status: 'draft' | 'sent' | 'paid' | 'void'; due_date: string; overdue: boolean }
interface Data { invoices: Invoice[]; totals: Record<string, { owed: number; overdue: number; paid: number }> }

const money = (n: number, c: string) => `${c} ${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const ACTIONS: Record<Invoice['status'], [Invoice['status'], string][]> = {
  draft: [['sent', 'Mark sent'], ['void', 'Void']], sent: [['paid', 'Mark paid'], ['void', 'Void']], paid: [['sent', 'Undo paid']], void: [],
};

/** Records what a client owes and has paid. No payment is taken here. */
export const Invoices: FC<{ leadId: number }> = ({ leadId }) => {
  const list = useApi<Data>(`/api/invoices?lead_id=${leadId}`);
  const [form, setForm] = useState({ description: '', amount: '', currency: 'USD', due_date: '' });
  const [error, setError] = useState('');

  const act = async (work: () => Promise<unknown>) => {
    setError('');
    try { await work(); list.reload(); } catch (e) { setError((e as Error).message); }
  };
  const add = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      await send('/api/invoices', 'POST', { lead_id: leadId, ...form, amount: Number(form.amount), currency: form.currency.toUpperCase() });
      setForm({ ...form, description: '', amount: '', due_date: '' });
    });
  };

  return (
    <Card>
      <h3 className="text-sm font-semibold text-white">Invoices</h3>
      {Object.entries(list.data?.totals ?? {}).map(([c, t]) => (
        <p key={c} className="text-xs text-slate-400">Owed {money(t.owed, c)}{t.overdue > 0 && <span className="text-amber-300"> ({money(t.overdue, c)} overdue)</span>} · Paid {money(t.paid, c)}</p>
      ))}
      <ul className="divide-y divide-slate-800 my-2">
        {(list.data?.invoices ?? []).map((i) => (
          <li key={i.id} className="py-2 flex flex-wrap items-center gap-2 text-xs">
            <span className="font-medium text-slate-100">{i.number}</span>
            <span className="flex-1 min-w-[8rem] truncate text-slate-400">{i.description} · due {i.due_date}</span>
            <span className="tabular text-slate-200">{money(i.amount, i.currency)}</span>
            <Badge tone={i.status === 'paid' ? 'good' : i.overdue ? 'warn' : 'neutral'}>{i.overdue ? 'overdue' : i.status}</Badge>
            {ACTIONS[i.status].map(([to, label]) => (
              <Button key={to} small aria-label={`${label} ${i.number}`} onClick={() => act(() => send(`/api/invoices/${i.id}/status`, 'POST', { status: to }))}>{label}</Button>
            ))}
          </li>
        ))}
      </ul>
      {list.data && list.data.invoices.length === 0 && <p className="text-xs text-slate-500 mb-2">No invoices yet.</p>}
      <form onSubmit={add} className="grid gap-2 sm:grid-cols-[2fr_1fr_5rem_1fr_auto]">
        <input className={field} aria-label="Invoice description" placeholder="What is it for?" required maxLength={500} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <input className={field} aria-label="Invoice amount" type="number" min="0.01" step="0.01" placeholder="Amount" required value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
        <input className={field} aria-label="Invoice currency" maxLength={3} required value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })} />
        <input className={field} aria-label="Invoice due date" type="date" required value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
        <Button small type="submit">Add invoice</Button>
      </form>
      {(error || list.error) && <p role="alert" className="text-xs text-rose-300 mt-2">{error || String(list.error)}</p>}
    </Card>
  );
};
