import { useMemo, useState } from 'react';
import { dateBR, useCertificates, useDashboardOverview, useProductivityOverview } from '@/lib/hooks/useOperations';
import { DashboardHero, QuickActions } from '@/features/dashboard/components/DashboardHero';
import { DailyFocusCard } from '@/features/dashboard/components/DailyFocusCard';
import { MetricsGrid } from '@/features/dashboard/components/MetricsGrid';
import { ClientAttentionList } from '@/features/dashboard/components/ClientAttentionList';
import { FiscalWeekTimeline } from '@/features/dashboard/components/FiscalWeekTimeline';
import { PendingDocumentsCard } from '@/features/dashboard/components/PendingDocumentsCard';
import { MonthlyClosingCard } from '@/features/dashboard/components/MonthlyClosingCard';
import { PortfolioRiskCard, type PortfolioFactor } from '@/features/dashboard/components/PortfolioRiskCard';
import { FirstStepsCard } from '@/features/dashboard/components/FirstStepsCard';
import { certificateExpiryCounts } from '@/lib/certificateExpiry';
import { formatBRL } from '@/lib/format';
import { ModoFocoModal } from '@/features/dashboard/components/ModoFocoModal';
import { ErrorState } from '@/components/ui/ErrorState';
import { addLocalDays, daysUntilLocal, isSameLocalDay, localDayLabel, toLocalISODate } from '@/lib/dates';

export function DashboardPage() {
  const [isModoFocoOpen, setIsModoFocoOpen] = useState(false);
  const { data, isLoading, isError, refetch } = useDashboardOverview();
  // Sem nenhum dado (erro na primeira carga), os blocos mostrariam zeros falsos.
  const semDados = isError && !data;
  const { data: prod } = useProductivityOverview();
  const { data: certificates } = useCertificates();

  // CER-01: até 15 dias é crítico; de 16 a 30 dias, atenção.
  const certCounts = useMemo(() => certificateExpiryCounts(certificates ?? []), [certificates]);

  const upcomingDeadlines = useMemo(
    () => data?.upcoming_deadlines ?? [],
    [data?.upcoming_deadlines]
  );
  const recentReceivables = useMemo(
    () => data?.recent_receivables ?? [],
    [data?.recent_receivables]
  );

  const todaysDeadlines = useMemo(
    () => upcomingDeadlines.filter((item) => daysUntilLocal(item.due_date) === 0),
    [upcomingDeadlines]
  );

  // Focus Items for DailyFocusCard
  const focusItems = useMemo(() => {
    const items = [
      {
        id: 'deadlines-today',
        label: 'obrigações vencem hoje',
        value: todaysDeadlines.length,
        tone: todaysDeadlines.length > 0 ? ('danger' as const) : ('success' as const),
      },
      {
        id: 'deadlines-overdue',
        label: 'obrigações em atraso',
        value: data?.overdue_deadlines ?? 0,
        tone: (data?.overdue_deadlines ?? 0) > 0 ? ('danger' as const) : ('success' as const),
      },
      {
        id: 'docs-review',
        label: 'documentos aguardando conferência',
        value: prod?.docs_awaiting_approval ?? 0,
        tone: (prod?.docs_awaiting_approval ?? 0) > 0 ? ('warning' as const) : ('success' as const),
      },
      {
        id: 'certificates-critical',
        label: 'certificados vencem em até 15 dias',
        value: certCounts.within15,
        tone: 'danger' as const,
      },
      {
        id: 'certificates',
        label: 'certificados vencem de 16 a 30 dias',
        value: certCounts.from16to30,
        tone: 'warning' as const,
      },
    ];

    return items.filter((item) => item.value > 0).slice(0, 3);
  }, [certCounts, data?.overdue_deadlines, prod?.docs_awaiting_approval, todaysDeadlines.length]);

  const totalFocusCount = focusItems.reduce((sum, item) => sum + item.value, 0);

  // Metrics for MetricsGrid
  const metrics = useMemo(
    () => [
      {
        id: 'obligations',
        label: 'Obrigações em aberto',
        value: data?.pending_deadlines ?? 0,
        detail: `${data?.overdue_deadlines ?? 0} atrasadas`,
        icon: 'calendar' as const,
      },
      {
        id: 'clients',
        label: 'Clientes ativos',
        value: data?.active_clients ?? 0,
        detail: 'carteira atual',
        icon: 'users' as const,
      },
      {
        id: 'documents',
        label: 'Documentos pendentes',
        value: prod?.docs_awaiting_approval ?? 0,
        detail: 'aguardando conferência',
        icon: 'document' as const,
      },
      {
        id: 'receivables',
        label: 'Recebíveis em atraso',
        value: data?.overdue_receivables ?? 0,
        detail: formatBRL(data?.receivables_amount_overdue ?? 0),
        icon: 'receipt' as const,
      },
    ],
    [data, prod]
  );

  // Clients needing attention for ClientAttentionList
  const attentionClients = useMemo(() => {
    const fromPending =
      prod?.clients_with_most_pending.map((client) => ({
        id: `pending-${client.client_id}`,
        clientId: client.client_id,
        name: client.client_name,
        reason:
          client.pending_count === 1
            ? '1 pendência operacional aberta'
            : `${client.pending_count} pendências operacionais abertas`,
        risk: (client.pending_count >= 3 ? 'Alto' : 'Médio') as 'Alto' | 'Médio',
        icon: 'alert' as const,
      })) ?? [];

    const fromOverdueReceivables = recentReceivables
      .filter((item) => item.status === 'overdue')
      .map((item) => ({
        id: `receivable-${item.id}`,
        clientId: item.client_id,
        name: item.client_name,
        reason: `Recebível em atraso de ${formatBRL(item.amount)}`,
        risk: 'Médio' as const,
        icon: 'clock' as const,
      }));

    const allClients = [...fromPending, ...fromOverdueReceivables];
    const unique = new Map<string, (typeof allClients)[0]>();

    allClients.forEach((item) => {
      if (!unique.has(item.name)) {
        unique.set(item.name, item);
      }
    });

    return Array.from(unique.values()).slice(0, 5);
  }, [prod?.clients_with_most_pending, recentReceivables]);

  // Timeline for FiscalWeekTimeline
  const weekTimeline = useMemo(() => {
    const today = new Date();

    return Array.from({ length: 5 }, (_, index) => {
      const date = addLocalDays(today, index);

      const dayDeadlines = upcomingDeadlines
        .filter((deadline) => isSameLocalDay(deadline.due_date, date))
        .map((deadline) => ({
          id: deadline.id,
          title: deadline.title,
          clientId: deadline.client_id,
          type: 'obligation' as const,
          status: deadline.status === 'completed' ? ('completed' as const) : ('pending' as const),
          time: undefined,
        }));

      return {
        day: localDayLabel(date, today),
        date: dateBR(toLocalISODate(date)),
        isToday: index === 0,
        items: dayDeadlines,
      };
    });
  }, [upcomingDeadlines]);

  // Documents for PendingDocumentsCard (documentos recebidos aguardando conferência)
  const pendingDocuments = useMemo(
    () =>
      (prod?.pending_documents ?? []).map((doc) => ({
        id: doc.id,
        clientName: doc.client_name,
        documentType: doc.document_name,
        daysWaiting: doc.days_waiting,
        status: 'received' as const,
      })),
    [prod?.pending_documents]
  );

  // Monthly closing stats for MonthlyClosingCard
  const closingStats = useMemo(() => {
    const total = (prod?.total_delivered ?? 0) + (prod?.total_pending ?? 0) + (prod?.total_in_progress ?? 0) + (prod?.total_overdue ?? 0);
    const completed = prod?.total_delivered ?? 0;
    const completionPercentage = total > 0 ? Math.round((completed / total) * 100) : 0;

    return {
      completed: prod?.total_delivered ?? 0,
      inProgress: prod?.total_in_progress ?? 0,
      blockedByClient: prod?.total_blocked ?? 0,
      overdue: prod?.total_overdue ?? 0,
      total,
      completionPercentage,
    };
  }, [prod]);

  // Saúde da carteira: só contagens reais por fator, sem pontuação (PAI-02, D-11).
  const portfolioFactors = useMemo<PortfolioFactor[]>(
    () => [
      {
        id: 'overdue-deadlines',
        label: 'obrigações em atraso',
        count: data?.overdue_deadlines ?? 0,
        status: 'critical',
        onAction: () => setIsModoFocoOpen(true),
        actionLabel: 'Resolver',
      },
      {
        id: 'certificates-critical',
        label: 'certificados vencem em até 15 dias',
        count: certCounts.within15,
        status: 'critical',
        href: '/certificados',
        actionLabel: 'Ver certificados',
      },
      {
        id: 'certificates-warning',
        label: 'certificados vencem de 16 a 30 dias',
        count: certCounts.from16to30,
        status: 'warning',
        href: '/certificados',
        actionLabel: 'Ver certificados',
      },
      {
        id: 'overdue-receivables',
        label: 'honorários em atraso',
        count: data?.overdue_receivables ?? 0,
        status: 'critical',
        href: '/financeiro',
        actionLabel: 'Cobrar',
      },
      {
        id: 'pending-docs',
        label: 'documentos para conferir',
        count: prod?.docs_awaiting_approval ?? 0,
        status: 'warning',
        href: '/documentos',
        actionLabel: 'Conferir',
      },
    ],
    [certCounts, data?.overdue_deadlines, data?.overdue_receivables, prod?.docs_awaiting_approval]
  );

  // Frase-resumo do topo: pendências e prazos primeiro.
  const summary = useMemo(() => {
    const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
    const overdue = data?.overdue_deadlines ?? 0;
    const docs = prod?.docs_awaiting_approval ?? 0;
    const parts: string[] = [];
    if (todaysDeadlines.length > 0) parts.push(`${plural(todaysDeadlines.length, 'obrigação vence', 'obrigações vencem')} hoje`);
    if (overdue > 0) parts.push(plural(overdue, 'obrigação em atraso', 'obrigações em atraso'));
    if (certCounts.within15 > 0) parts.push(`${plural(certCounts.within15, 'certificado vence', 'certificados vencem')} em até 15 dias`);
    if (docs > 0) parts.push(`${plural(docs, 'documento', 'documentos')} para conferir`);
    return parts.length > 0 ? `${parts.join(' · ')}.` : 'Nada urgente agora. Acompanhe a semana abaixo.';
  }, [certCounts.within15, data?.overdue_deadlines, prod?.docs_awaiting_approval, todaysDeadlines.length]);

  const currentMonth = new Date().toLocaleDateString('pt-BR', { month: 'long' });
  const currentYear = new Date().getFullYear();

  return (
    <div className="min-h-full text-foreground">
      <div className="page-enter mx-auto max-w-[1400px] space-y-6">
        {/* 1. O que fazer agora: resumo do dia */}
        <div>
          <DashboardHero
            isError={isError && !semDados}
            isLoading={isLoading}
            summary={summary}
            hasPending={totalFocusCount > 0}
            onStartFocusMode={() => setIsModoFocoOpen(true)}
          />
        </div>

        {/* Conta nova: o próximo passo antes de qualquer número (PAI-01). */}
        <div>
          <FirstStepsCard />
        </div>

        {semDados ? (
          <ErrorState
            title="Não foi possível carregar o painel."
            description="Prazos, clientes e números aparecem assim que a conexão voltar."
            onRetry={() => void refetch()}
          />
        ) : (
          <>
            {/* 2. Prazos e pendências: foco do dia + agenda da semana */}
            <div className="grid gap-6 lg:grid-cols-[1fr_2fr]">
              <div id="tour-focus">
                <DailyFocusCard
                  focusItems={focusItems}
                  totalCount={totalFocusCount}
                  isLoading={isLoading}
                  onStartFocusMode={() => setIsModoFocoOpen(true)}
                />
              </div>

              <div id="tour-deadlines">
                <FiscalWeekTimeline timeline={weekTimeline} isLoading={isLoading} />
              </div>
            </div>

            <div className="grid gap-6 xl:grid-cols-2">
              <div id="tour-attention">
                <ClientAttentionList clients={attentionClients} isLoading={isLoading} />
              </div>

              <div>
                <PendingDocumentsCard
                  documents={pendingDocuments}
                  totalPending={prod?.docs_awaiting_approval ?? 0}
                  isLoading={isLoading}
                />
              </div>
            </div>
          </>
        )}

        {/* 3. Ações */}
        <div>
          <QuickActions />
        </div>

        {!semDados && (
          <>
            {/* 4. Números da carteira */}
            <div>
              <MetricsGrid metrics={metrics} />
            </div>

            <div className="grid gap-6 xl:grid-cols-2">
              <div>
                <MonthlyClosingCard
                  month={currentMonth}
                  year={currentYear}
                  stats={closingStats}
                  isLoading={isLoading}
                />
              </div>

              <div id="tour-risk">
                <PortfolioRiskCard factors={portfolioFactors} isLoading={isLoading} />
              </div>
            </div>
          </>
        )}
      </div>

      <ModoFocoModal isOpen={isModoFocoOpen} onClose={() => setIsModoFocoOpen(false)} />
    </div>
  );
}
