import { useMemo, useState } from 'react';
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue';
import { useQuery } from '@tanstack/react-query';
import {
  Target, AlertTriangle, Clock, Calendar, Users, Building2,
  FileText, Search, RefreshCw, ChevronRight, SearchX,
  ListChecks, Coins, ShieldCheck, FolderKanban, CalendarCheck2, Fingerprint,
} from 'lucide-react';
import { PageHeader } from '@/components/ui/PageHeader';
import { MetricCard } from '@/components/ui/OperationalStates';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonList } from '@/components/ui/LoadingSkeleton';
import { Select } from '@/components/ui/Select';
import { RiskBadge, StatusBadge } from '@/components/ui/StatusBadge';
import { FeatureGate } from '@/components/ui/FeatureGate';
import { cn } from '@/lib/utils';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { fetchFocusItems, type FocusGroup, type FocusItem, type FocusItemType } from '@/features/focus/api';
import { sortFocusItems, type SortMode } from '@/features/focus/sort';

const GROUP_CONFIG: Record<FocusGroup, { label: string; icon: typeof AlertTriangle; color: string; bg: string }> = {
  critical: { label: 'Crítico', icon: AlertTriangle, color: 'text-destructive', bg: 'border-destructive/30 bg-destructive/5' },
  today: { label: 'Hoje', icon: Clock, color: 'text-warning', bg: 'border-warning/20 bg-warning/5' },
  week: { label: 'Esta semana', icon: Calendar, color: 'text-warning', bg: 'border-warning/20 bg-warning/5' },
  waiting_client: { label: 'Aguardando cliente', icon: Users, color: 'text-info', bg: 'border-info/20 bg-info/5' },
  waiting_organ: { label: 'Aguardando órgão', icon: Building2, color: 'text-info', bg: 'border-info/20 bg-info/5' },
};

const TYPE_ICONS: Record<FocusItemType, typeof FileText> = {
  obligation: ListChecks,
  invoice: FileText,
  guide: Coins,
  ecac: ShieldCheck,
  document: FolderKanban,
  closing: CalendarCheck2,
  certificate: Fingerprint,
  power: FileText,
};

export function FocoPage() {
  const [search, setSearch] = useState('');
  const [activeGroup, setActiveGroup] = useState<FocusGroup | 'all'>('all');
  const [sortMode, setSortMode] = useState<SortMode>('priority');

  const { data: items, isLoading, error, refetch, isRefetching } = useQuery({
    queryKey: ['focus-items'],
    queryFn: fetchFocusItems,
  });

  const allItems = useMemo(() => items ?? [], [items]);
  const debouncedSearch = useDebouncedValue(search);

  const handleRefresh = async () => {
    await refetch();
    toast.success('Lista de foco atualizada.');
  };

  const groups = Object.entries(GROUP_CONFIG) as [FocusGroup, typeof GROUP_CONFIG[FocusGroup]][];

  const filtered = useMemo(() => {
    const q = debouncedSearch.toLowerCase();
    const matches = allItems.filter(item => {
      if (activeGroup !== 'all' && item.group !== activeGroup) return false;
      if (q && !item.title.toLowerCase().includes(q) &&
          !item.client.toLowerCase().includes(q)) return false;
      return true;
    });
    return sortFocusItems(matches, sortMode);
  }, [allItems, activeGroup, debouncedSearch, sortMode]);

  const clearFilters = () => {
    setSearch('');
    setActiveGroup('all');
  };

  const criticalCount = allItems.filter(i => i.group === 'critical').length;
  const todayCount = allItems.filter(i => i.group === 'today').length;
  const waitingCount = allItems.filter(i => ['waiting_client', 'waiting_organ'].includes(i.group)).length;

  return (
    <FeatureGate feature="feature_monthly_closing">
      <div className="space-y-6">
        <PageHeader
          title="Foco de hoje"
          subtitle="O que pede ação agora, do mais urgente ao menos urgente: risco, depois prazo, depois cliente."
          icon={<Target className="h-5 w-5" />}
          actions={
            <button
              type="button"
              onClick={handleRefresh}
              disabled={isRefetching}
              aria-label="Atualizar lista de foco"
              className="flex items-center gap-2 rounded-lg bg-muted px-3 py-2 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors disabled:opacity-60"
            >
              <RefreshCw className={cn('h-4 w-4', isRefetching && 'animate-spin')} aria-hidden="true" />
              <span className="hidden sm:inline">Atualizar</span>
            </button>
          }
        />

        {/* Metrics */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <MetricCard title="Críticos" value={criticalCount} icon={<AlertTriangle className="h-4 w-4" />} variant="danger" />
          <MetricCard title="Vencem hoje" value={todayCount} icon={<Clock className="h-4 w-4" />} variant="warning" />
          <MetricCard title="Aguardando cliente" value={waitingCount} icon={<Users className="h-4 w-4" />} variant="default" />
          <MetricCard title="Total pendente" value={allItems.length} icon={<Target className="h-4 w-4" />} variant="default" />
        </div>

        {/* Group filter tabs */}
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => setActiveGroup('all')}
            className={cn('rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
              activeGroup === 'all' ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:text-foreground')}
          >
            Todos ({allItems.length})
          </button>
          {groups.map(([key, cfg]) => {
            const count = allItems.filter(i => i.group === key).length;
            if (count === 0) return null;
            return (
              <button
                key={key}
                onClick={() => setActiveGroup(key)}
                className={cn('flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
                  activeGroup === key ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:text-foreground')}
              >
                <cfg.icon className="h-3 w-3" />
                {cfg.label} ({count})
              </button>
            );
          })}
        </div>

        {/* Busca e ordem */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <input
              type="search"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Buscar por título ou cliente..."
              aria-label="Buscar itens de foco por título ou cliente"
              className="w-full rounded-lg border border-border bg-card py-2.5 pl-9 pr-4 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            <span className="shrink-0">Ordenar por</span>
            <Select
              value={sortMode}
              onChange={e => setSortMode(e.target.value as SortMode)}
              className="sm:w-[160px]"
              aria-label="Ordenar por"
            >
              <option value="priority">Prioridade</option>
              <option value="deadline">Prazo</option>
              <option value="client">Cliente</option>
            </Select>
          </label>
        </div>

        {/* Content */}
        {isLoading ? (
          <SkeletonList count={5} />
        ) : error ? (
          <ErrorState
            title="Não foi possível carregar o Foco de hoje."
            description="Confira a conexão e tente de novo."
            onRetry={() => void refetch()}
          />
        ) : (
          <>
            {/* Groups */}
            {activeGroup === 'all'
              ? groups.map(([key, cfg]) => {
                  const groupItems = filtered.filter(i => i.group === key);
                  if (groupItems.length === 0) return null;
                  return (
                    <FocusGroupSection key={key} config={cfg} items={groupItems} />
                  );
                })
              : <FocusGroupSection
                  config={GROUP_CONFIG[activeGroup as FocusGroup]}
                  items={filtered}
                />
            }

            {allItems.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-3 py-16 text-center">
                <div className="flex h-12 w-12 items-center justify-center rounded-full bg-success/10">
                  <Target className="h-6 w-6 text-success" aria-hidden="true" />
                </div>
                <p className="text-sm font-medium text-foreground">Nenhum item pendente</p>
                <p className="text-xs text-muted-foreground">Você está em dia. Bom trabalho!</p>
              </div>
            ) : filtered.length === 0 ? (
              <EmptyState
                variant="card"
                icon={SearchX}
                title="Nada encontrado"
                description={
                  debouncedSearch
                    ? `Nenhum item com "${debouncedSearch}" no título ou no nome do cliente.`
                    : 'Nenhum item neste grupo.'
                }
                action={{ label: 'Limpar busca', onClick: clearFilters }}
              />
            ) : null}
          </>
        )}
      </div>
    </FeatureGate>
  );
}

function FocusGroupSection({
  config,
  items,
}: {
  config: typeof GROUP_CONFIG[FocusGroup];
  items: FocusItem[];
}) {
  return (
    <div>
      <div className={cn('mb-3 flex items-center gap-2 rounded-lg border px-3 py-2', config.bg)}>
        <config.icon className={cn('h-4 w-4', config.color)} />
        <span className={cn('text-sm font-semibold', config.color)}>{config.label}</span>
        <span className="ml-auto text-xs text-muted-foreground">{items.length} item{items.length !== 1 ? 's' : ''}</span>
      </div>
      <div className="space-y-2">
        {items.map(item => <FocusItemCard key={item.id} item={item} />)}
      </div>
    </div>
  );
}

function FocusItemCard({ item }: { item: FocusItem }) {
  const Icon = TYPE_ICONS[item.type] ?? FileText;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-border bg-card p-4 transition-all hover:border-primary/30 hover:shadow-sm">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
        <Icon className="h-4 w-4 text-muted-foreground" />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium text-foreground">{item.title}</span>
          <RiskBadge risk={item.risk} />
          <StatusBadge status={item.status} />
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <span className="flex items-center gap-1"><Users className="h-3 w-3" />{item.client}</span>
          <span className="flex items-center gap-1"><Calendar className="h-3 w-3" />{item.competence}</span>
          <span className="flex items-center gap-1"><Clock className="h-3 w-3" />Prazo: {item.deadline}</span>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        {item.primaryAction.href && (
          <Link
            to={item.primaryAction.href}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-input bg-card px-3 text-xs font-medium text-foreground transition-colors hover:border-muted-foreground/30 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {item.primaryAction.label}
            <ChevronRight className="h-3 w-3" aria-hidden="true" />
          </Link>
        )}
        {item.secondaryAction?.href && (
          <Link
            to={item.secondaryAction.href}
            className="inline-flex h-8 items-center gap-1 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {item.secondaryAction.label}
          </Link>
        )}
      </div>
    </div>
  );
}
