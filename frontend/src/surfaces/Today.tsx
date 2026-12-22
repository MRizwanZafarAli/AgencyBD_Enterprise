import type { FC } from 'react';
import { Meetings } from '../components/clients/Meetings';
import type { Surface } from '../types';
import type { Me } from '../lib/api';
import { AuditorDashboard } from '../components/dashboards/AuditorDashboard';
import { SdrDashboard } from '../components/dashboards/SdrDashboard';
import { GrowthLeadDashboard } from '../components/dashboards/GrowthLeadDashboard';
import { AdminDashboard } from '../components/dashboards/AdminDashboard';
import { ErrorBoundary } from '../components/shared/ErrorBoundary';
import { TodayOverview } from '../components/today/TodayOverview';
import { Scorecard } from '../components/today/Scorecard';
import { FollowupsPanel } from '../components/clients/FollowupsPanel';

export const Today: FC<{
  onOpenClient: (leadId: number) => void;
  onSettings: (section?: string) => void;
  onGo: (s: Surface) => void;
  onSearch?: (q: string) => void;
  identity?: Me | null;
  onSendEmail?: (params: { recipient: string; recipientName?: string; companyName?: string; subject?: string; body?: string; leadId?: number }) => void;
  onOpenScraper?: (url: string, mode?: 'general' | 'client_audit' | 'job_spec' | 'local_audit', title?: string) => void;
}> = ({ onOpenClient, onSettings, onGo, onSearch, identity, onSendEmail, onOpenScraper }) => {
  const role = identity?.role || 'super_admin';

  if (!identity) {
    return <div className="text-slate-400 text-sm">Loading workspace identity…</div>;
  }

  let dashboard;
  if (role === 'auditor') {
    dashboard = (
      <ErrorBoundary fallbackTitle="Auditor Dashboard Error">
        <AuditorDashboard identity={identity} onGo={onGo} onOpenClient={onOpenClient} />
      </ErrorBoundary>
    );
  } else if (role === 'sdr_rep') {
    dashboard = (
      <ErrorBoundary fallbackTitle="SDR Dashboard Error">
        <SdrDashboard identity={identity} onGo={onGo} onOpenClient={onOpenClient} onSearch={onSearch} onOpenScraper={onOpenScraper} />
      </ErrorBoundary>
    );
  } else if (role === 'growth_lead') {
    dashboard = (
      <ErrorBoundary fallbackTitle="Growth Lead Dashboard Error">
        <GrowthLeadDashboard identity={identity} onGo={onGo} onOpenClient={onOpenClient} onSettings={onSettings} onOpenScraper={onOpenScraper} />
      </ErrorBoundary>
    );
  } else {
    dashboard = (
      <ErrorBoundary fallbackTitle="Admin Dashboard Error">
        <AdminDashboard identity={identity} onGo={onGo} onSettings={onSettings} onOpenClient={onOpenClient} onSendEmail={onSendEmail} />
      </ErrorBoundary>
    );
  }

  // Every tier sees "what matters now" first (client messages waiting, clients to chase, approvals), then its
  // own dashboard, then the weekly scorecard and the follow-ups that are due.
  return (
    <div className="space-y-6">
      <ErrorBoundary fallbackTitle="Focus list error">
        <TodayOverview focusOnly onGo={(surface, opts) => { if (opts?.leadId) onOpenClient(opts.leadId); else if (opts?.section) onSettings(opts.section); else onGo(surface); }} />
      </ErrorBoundary>
      {dashboard}
      <ErrorBoundary fallbackTitle="Scorecard error">
        <Meetings onOpenClient={onOpenClient} />
        <Scorecard />
      </ErrorBoundary>
      {role !== 'sdr_rep' && <FollowupsPanel onOpenClient={onOpenClient} />}
    </div>
  );
};
