'use client';
import { useState, useEffect, useMemo } from 'react';
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue';
import { useLocation } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import {
  Plus,
  Trash2,
  CheckCircle2,
  TrendingDown,
  LayoutGrid,
  List,
  Search,
  DollarSign,
  CreditCard,
  AlertTriangle,
  BarChart3,
  Calendar,
  User,
  RefreshCw,
} from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle, MetricCard } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Dialog } from '@/components/ui/Dialog';
import { FormField } from '@/components/ui/FormField';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonTable } from '@/components/ui/LoadingSkeleton';
import { PageHeader } from '@/components/ui/PageHeader';
import { Money } from '@/components/ui/Money';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from '@/components/ui/Table';
import {
  dateBR,
  useClients,
  useReceivables,
  useCreateReceivable,
  useUpdateReceivable,
  useDeleteReceivable,
  useInadimplenciaReport,
  useGenerateMonthlyReceivables,
  type ReceivableCreate,
  type ReceivableStatus,
} from '@/lib/hooks/useOperations';
import { SyncRowMarker } from '@/components/SyncRowMarker';
import { usePermission } from '@/lib/hooks/usePermission';
import { formatBRL, maskBRLInput, parseBRL } from '@/lib/format';
import { getApiErrorMessage } from '@/lib/api';
import { competenceLabel, toCompetence } from '@/lib/dates';

const schema = z.object({
  client_id: z.string().min(1, 'Selecione um cliente'),
  description: z.string().min(2, 'Descrição deve ter ao menos 2 caracteres'),
  amount: z.preprocess(
    (val) => (typeof val === 'string' ? parseBRL(val) : val),
    z.number().positive('Valor deve ser maior que zero')
  ),
  due_date: z.string().min(1, 'Data é obrigatória'),
  status: z.enum(['pending', 'paid', 'overdue', 'cancelled']),
  paid_at: z.string().optional(),
  notes: z.string().optional(),
});

type FormValues = z.infer<typeof schema>;

const statusLabel: Record<ReceivableStatus, string> = {
  pending: 'Em aberto',
  paid: 'Pago',
  overdue: 'Atrasado',
  cancelled: 'Cancelado',
};

const statusVariant: Record<ReceivableStatus, 'warning' | 'success' | 'error' | 'default'> = {
  pending: 'warning',
  paid: 'success',
  overdue: 'error',
  cancelled: 'default',
};

export function FinancePage() {
  const { confirm, confirmDialog } = useConfirm();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [selectedClient, setSelectedClient] = useState('');
  const [selectedStatus, setSelectedStatus] = useState('');
  const [viewMode, setViewMode] = useState<'list' | 'grid'>(() =>
    // Abaixo de 1024 px a tabela não cabe sem rolagem lateral: começa em cartões.
    typeof window !== 'undefined' && window.innerWidth < 1024 ? 'grid' : 'list',
  );

  const { data: receivables, isLoading, isError, refetch } = useReceivables();
  const { data: clients } = useClients();
  const { hasRole } = usePermission();
  const isAdminOrOwner = hasRole('admin');
  const { data: inadimplencia } = useInadimplenciaReport();
  const location = useLocation();

  // Abre o dialog automaticamente quando vindo do dashboard com state { openCreate: true }
  useEffect(() => {
    if ((location.state as { openCreate?: boolean } | null)?.openCreate) {
      setOpen(true);
      window.history.replaceState({}, '');
    }
  }, [location.state]);

  const createMutation = useCreateReceivable();
  const updateMutation = useUpdateReceivable();
  const deleteMutation = useDeleteReceivable();
  const generateMonthly = useGenerateMonthlyReceivables();
  const [generateOpen, setGenerateOpen] = useState(false);
  const [generateMonth, setGenerateMonth] = useState(() => toCompetence(new Date()));
  const generateMonthOptions = (() => {
    const now = new Date();
    return [1, 0, -1].map((offset) => toCompetence(new Date(now.getFullYear(), now.getMonth() + offset, 1)));
  })();
  const billableClients = (clients ?? []).filter(
    (c) => c.status === 'active' && Number(c.monthly_fee ?? 0) > 0,
  ).length;

  async function handleGenerateMonthly() {
    try {
      const r = await generateMonthly.mutateAsync(generateMonth);
      toast.success(
        r.created > 0
          ? `${r.created} mensalidade${r.created === 1 ? '' : 's'} gerada${r.created === 1 ? '' : 's'} para ${competenceLabel(r.year_month)}` +
              (r.skipped_duplicates > 0 ? ` (${r.skipped_duplicates} já existia${r.skipped_duplicates === 1 ? '' : 'm'})` : '')
          : `Nenhuma mensalidade nova: ${r.skipped_duplicates} cliente${r.skipped_duplicates === 1 ? '' : 's'} já tinha${r.skipped_duplicates === 1 ? '' : 'm'} cobrança em ${competenceLabel(r.year_month)}.`,
      );
      setGenerateOpen(false);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível gerar as mensalidades.'));
    }
  }

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.input<typeof schema>, unknown, FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { status: 'pending' },
  });

  async function onSubmit(values: FormValues) {
    const payload: ReceivableCreate = {
      ...values,
      paid_at: values.paid_at || undefined,
    };
    try {
      await createMutation.mutateAsync(payload);
      toast.success('Cobrança registrada');
      reset();
      setOpen(false);
    } catch {
      toast.error('Erro ao registrar cobrança. Tente novamente.');
    }
  }

  async function handleMarkPaid(id: string) {
    try {
      await updateMutation.mutateAsync({
        id,
        payload: { status: 'paid', paid_at: new Date().toISOString().split('T')[0] },
      });
      toast.success('Marcado como pago');
    } catch {
      toast.error('Erro ao atualizar cobrança');
    }
  }

  async function handleDelete(id: string, description: string) {
    const ok = await confirm({
      title: `Excluir a cobrança "${description}"?`,
      description: 'Ela fica no histórico como Cancelada.',
      confirmLabel: 'Excluir',
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteMutation.mutateAsync(id);
      toast.success('Cobrança cancelada');
    } catch {
      toast.error('Erro ao cancelar cobrança');
    }
  }

  const openTotal = (receivables ?? [])
    .filter((r) => r.status === 'pending' || r.status === 'overdue')
    .reduce((sum, r) => sum + Number(r.amount), 0);

  const paidTotal = (receivables ?? [])
    .filter((r) => r.status === 'paid')
    .reduce((sum, r) => sum + Number(r.amount), 0);

  const overdueTotal = (receivables ?? [])
    .filter((r) => r.status === 'overdue')
    .reduce((sum, r) => sum + Number(r.amount), 0);

  const paidList = (receivables ?? []).filter((r) => r.status === 'paid');
  const ticketMedio = paidList.length > 0
    ? paidList.reduce((sum, r) => sum + Number(r.amount), 0) / paidList.length
    : 0;

  const debouncedSearch = useDebouncedValue(search);
  const filteredReceivables = useMemo(() => {
    const query = debouncedSearch.toLowerCase();
    return (receivables ?? []).filter((r) => {
      const client = clients?.find((c) => c.id === r.client_id);
      const clientName = client?.name?.toLowerCase() || '';
      const desc = r.description?.toLowerCase() || '';
      const notes = r.notes?.toLowerCase() || '';

      const matchesSearch = clientName.includes(query) || desc.includes(query) || notes.includes(query);
      const matchesClient = !selectedClient || r.client_id === selectedClient;
      const matchesStatus = !selectedStatus || r.status === selectedStatus;

      return matchesSearch && matchesClient && matchesStatus;
    });
  }, [receivables, clients, debouncedSearch, selectedClient, selectedStatus]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Financeiro"
        subtitle="Acompanhe honorários recorrentes, vencimentos e cobranças em atraso."
        actions={
          <>
            {isAdminOrOwner && (
              <Button variant="outline" size="sm" onClick={() => setGenerateOpen(true)}>
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                Gerar mensalidades do mês
              </Button>
            )}
            <Button onClick={() => setOpen(true)} size="sm">
              <Plus className="h-4 w-4" aria-hidden="true" />
              Nova cobrança
            </Button>
          </>
        }
      />

      <Dialog
        open={generateOpen}
        onClose={() => setGenerateOpen(false)}
        title="Gerar mensalidades do mês"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setGenerateOpen(false)} disabled={generateMonthly.isPending}>
              Cancelar
            </Button>
            <Button onClick={handleGenerateMonthly} disabled={generateMonthly.isPending}>
              {generateMonthly.isPending ? 'Gerando...' : 'Confirmar'}
            </Button>
          </div>
        }
      >
        <div className="space-y-4 text-sm">
          <FormField label="Competência" htmlFor="generate_month">
            <Select id="generate_month" value={generateMonth} onChange={(e) => setGenerateMonth(e.target.value)}>
              {generateMonthOptions.map((ym) => (
                <option key={ym} value={ym}>
                  {competenceLabel(ym)}
                </option>
              ))}
            </Select>
          </FormField>
          <p className="text-muted-foreground">
            Cria uma cobrança "Honorários - {generateMonth}" para cada cliente ativo com honorário mensal
            cadastrado ({billableClients} cliente{billableClients === 1 ? '' : 's'}), com vencimento no dia de
            cobrança de cada um. Clientes que já têm a cobrança da competência são pulados — repetir não duplica.
          </p>
        </div>
      </Dialog>

      {isError && <ErrorState message="Não foi possível carregar as cobranças." onRetry={() => refetch()} />}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          title="A receber"
          value={isLoading ? '...' : formatBRL(openTotal)}
          icon={CreditCard}
        />
        <MetricCard
          title="Recebido"
          value={isLoading ? '...' : formatBRL(paidTotal)}
          icon={DollarSign}
          className="text-success"
        />
        <MetricCard
          title="Em atraso"
          value={isLoading ? '...' : formatBRL(overdueTotal)}
          icon={AlertTriangle}
          className="text-destructive"
        />
        <MetricCard
          title="Ticket médio"
          value={isLoading ? '...' : formatBRL(ticketMedio)}
          icon={BarChart3}
        />
      </div>

      {/* Filters Toolbar */}
      <Card className="p-4">
        <div className="flex flex-col lg:flex-row gap-4 justify-between lg:items-center">
          <div className="flex flex-1 flex-col sm:flex-row gap-3">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                placeholder="Buscar por descrição ou cliente..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                aria-label="Buscar cobranças"
                className="pl-9 bg-muted/20 border-border/50 focus:border-primary/50"
              />
            </div>

            <Select
              value={selectedClient}
              aria-label="Filtrar por cliente"
              onChange={(e) => setSelectedClient(e.target.value)}
              className="sm:w-[220px] bg-muted/20 border-border/50"
            >
              <option value="">Todos os clientes</option>
              {(clients ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>

            <Select
              value={selectedStatus}
              aria-label="Filtrar por status"
              onChange={(e) => setSelectedStatus(e.target.value)}
              className="sm:w-[180px] bg-muted/20 border-border/50"
            >
              <option value="">Todos os status</option>
              <option value="pending">Em aberto</option>
              <option value="paid">Pago</option>
              <option value="overdue">Atrasado</option>
              <option value="cancelled">Cancelado</option>
            </Select>
          </div>

          <div className="flex items-center gap-2 self-end lg:self-auto border-t lg:border-t-0 pt-3 lg:pt-0 border-border/30">
            <button
              type="button"
              onClick={() => setViewMode('grid')}
              className={`p-2 rounded-lg transition-colors ${
                viewMode === 'grid'
                  ? 'bg-primary/10 text-primary border border-primary/20'
                  : 'text-muted-foreground hover:bg-muted/30 border border-transparent'
              }`}
              title="Exibição em cards"
              aria-label="Exibição em cards"
              aria-pressed={viewMode === 'grid'}
            >
              <LayoutGrid className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode('list')}
              className={`p-2 rounded-lg transition-colors ${
                viewMode === 'list'
                  ? 'bg-primary/10 text-primary border border-primary/20'
                  : 'text-muted-foreground hover:bg-muted/30 border border-transparent'
              }`}
              title="Exibição em lista"
              aria-label="Exibição em lista"
              aria-pressed={viewMode === 'list'}
            >
              <List className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </Card>

      {/* Main List/Grid View */}
      {isLoading ? (
        <SkeletonTable rows={5} />
      ) : isError ? null : filteredReceivables.length === 0 ? (
        <Card>
          <CardContent className="pt-6">
            {(receivables ?? []).length > 0 ? (
              <EmptyState
                title="Nenhuma cobrança com esses filtros"
                description="Ajuste a busca, o cliente ou o status."
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      setSearch('');
                      setSelectedClient('');
                      setSelectedStatus('');
                    }}
                  >
                    Limpar filtros
                  </Button>
                }
              />
            ) : (
              <EmptyState
                title="Nenhuma cobrança registrada"
                description="Registre a primeira cobrança ou gere as mensalidades do mês."
                action={{ label: 'Nova cobrança', onClick: () => setOpen(true) }}
              />
            )}
          </CardContent>
        </Card>
      ) : viewMode === 'grid' ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filteredReceivables.map((r) => {
            const client = clients?.find((c) => c.id === r.client_id);
            const clientName = client?.name || 'Cliente desconhecido';

            return (
              <Card key={r.id} className="relative group hover:border-primary/30 p-5 flex flex-col justify-between">
                <div>
                  <div className="flex items-start justify-between mb-3 gap-2">
                    <h4 className="font-semibold text-foreground text-base leading-snug line-clamp-2">
                      {r.description}
                      <SyncRowMarker status={r._sync_status} error={r._sync_error} className="ml-1.5" />
                    </h4>
                    <Badge variant={statusVariant[r.status]} className="shrink-0">
                      {statusLabel[r.status]}
                    </Badge>
                  </div>

                  <div className="space-y-2 text-sm text-muted-foreground mt-3">
                    <div className="flex items-center gap-2">
                      <User className="h-4 w-4 text-primary/70 shrink-0" />
                      <span className="font-medium text-foreground truncate">{clientName}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <DollarSign className="h-4 w-4 text-primary/70 shrink-0" />
                      <Money value={r.amount} className="font-semibold text-foreground" />
                    </div>
                    <div className="flex items-center gap-2">
                      <Calendar className="h-4 w-4 text-primary/70 shrink-0" />
                      <span>Vencimento: <strong className={r.status === 'overdue' ? 'text-destructive' : 'text-foreground'}>{dateBR(r.due_date)}</strong></span>
                    </div>
                    {r.paid_at && (
                      <div className="flex items-center gap-2 text-xs text-success bg-success/5 px-2 py-1 rounded border border-success/10 w-fit">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span>Pago em: {dateBR(r.paid_at)}</span>
                      </div>
                    )}
                    {r.notes && (
                      <p className="text-xs italic bg-muted/20 p-2 rounded border border-border/20 mt-2 line-clamp-3">
                        {r.notes}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex items-center justify-end gap-2 mt-5 border-t border-border/20 pt-3">
                  {(r.status === 'pending' || r.status === 'overdue') && (
                    <Button
                      size="sm"
                      className="bg-success/10 text-success hover:bg-success/15 border border-success/20"
                      onClick={() => handleMarkPaid(r.id)}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 mr-1" />
                      Pago
                    </Button>
                  )}
                  {(r.status === 'pending' || r.status === 'overdue') && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => handleDelete(r.id, r.description)}
                      className="text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                      aria-label={`Excluir cobrança ${r.description}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </Button>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Descrição</TableHead>
              <TableHead>Cliente</TableHead>
              <TableHead>Valor</TableHead>
              <TableHead>Vencimento</TableHead>
              <TableHead className="hidden xl:table-cell">Pago em</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Ações</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredReceivables.map((r) => {
              const client = clients?.find((c) => c.id === r.client_id);
              const clientName = client?.name || 'Cliente desconhecido';

              return (
                <TableRow key={r.id}>
                  <TableCell>
                    <div className="font-semibold text-foreground">
                      {r.description}
                      <SyncRowMarker status={r._sync_status} error={r._sync_error} className="ml-1.5" />
                    </div>
                    {r.notes && (
                      <div className="text-xs text-muted-foreground max-w-[300px] truncate" title={r.notes}>
                        {r.notes}
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="min-w-[120px] font-medium text-foreground">{clientName}</TableCell>
                  <TableCell className="font-semibold text-foreground whitespace-nowrap">
                    <Money value={r.amount} />
                  </TableCell>
                  <TableCell>
                    <span className={r.status === 'overdue' ? 'text-destructive font-semibold' : 'text-muted-foreground'}>
                      {dateBR(r.due_date)}
                    </span>
                  </TableCell>
                  <TableCell className="hidden xl:table-cell text-muted-foreground whitespace-nowrap">{dateBR(r.paid_at)}</TableCell>
                  <TableCell>
                    <Badge variant={statusVariant[r.status]}>
                      {statusLabel[r.status]}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-2">
                      {(r.status === 'pending' || r.status === 'overdue') && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleMarkPaid(r.id)}
                          className="h-8 text-xs text-success hover:text-success hover:bg-success/10 gap-1"
                          title="Marcar como pago"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          <span>Pago</span>
                        </Button>
                      )}
                      {(r.status === 'pending' || r.status === 'overdue') && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleDelete(r.id, r.description)}
                          className="h-8 text-xs text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                          title="Excluir cobrança"
                          aria-label={`Excluir cobrança ${r.description}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}

      {/* Dialog Form for New Receivable */}
      <Dialog open={open} onClose={() => setOpen(false)} title="Nova cobrança">
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
          <FormField label="Cliente" htmlFor="client_id" error={errors.client_id?.message} required>
            <Select id="client_id" {...register('client_id')}>
              <option value="">Selecione o cliente</option>
              {(clients ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </FormField>

          <FormField label="Descrição" htmlFor="description" error={errors.description?.message} required>
            <Input id="description" placeholder="Ex.: Honorários contábeis - maio/2026" {...register('description')} />
          </FormField>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Valor (R$)" htmlFor="amount" error={errors.amount?.message} required>
              <Input
                id="amount"
                type="text"
                placeholder="0,00"
                {...register('amount', {
                  onChange: (e) => {
                    e.target.value = maskBRLInput(e.target.value);
                  },
                })}
              />
            </FormField>

            <FormField label="Vencimento" htmlFor="due_date" error={errors.due_date?.message} required>
              <Input id="due_date" type="date" {...register('due_date')} />
            </FormField>
          </div>

          <FormField label="Status" htmlFor="status" required>
            <Select id="status" {...register('status')}>
              <option value="pending">Em aberto</option>
              <option value="paid">Pago</option>
              <option value="overdue">Atrasado</option>
              <option value="cancelled">Cancelado</option>
            </Select>
          </FormField>

          <FormField label="Data de pagamento" htmlFor="paid_at" error={errors.paid_at?.message}>
            <Input id="paid_at" type="date" {...register('paid_at')} />
          </FormField>

          <FormField label="Observações" htmlFor="notes" error={errors.notes?.message}>
            <Input id="notes" placeholder="Referência, competência... (opcional)" {...register('notes')} />
          </FormField>

          <div className="flex justify-end gap-3 pt-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              Cancelar
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? 'Salvando...' : 'Salvar cobrança'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* ── Inadimplência Report (owner/admin) ── */}
      {isAdminOrOwner && inadimplencia && inadimplencia.total_clients > 0 && (
        <Card className="mt-8 border-destructive/20 dark:border-destructive/40 bg-card">
          <CardHeader>
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-destructive/10 border border-destructive/20">
                <TrendingDown className="h-4 w-4 text-destructive" />
              </div>
              <div>
                <CardTitle className="text-base font-semibold text-foreground">Relatório de inadimplência</CardTitle>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {inadimplencia.total_clients} cliente{inadimplencia.total_clients !== 1 ? 's' : ''} com recebíveis vencidos
                  &nbsp;·&nbsp;Total: <Money value={inadimplencia.total_overdue_amount} className="font-semibold text-destructive" />
                </p>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Cliente</TableHead>
                  <TableHead>E-mail</TableHead>
                  <TableHead className="text-right">Qtd. de cobranças</TableHead>
                  <TableHead className="text-right">Total vencido</TableHead>
                  <TableHead className="text-right">Dias em atraso</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {inadimplencia.clients.map((c) => (
                  <TableRow key={c.client_id}>
                    <TableCell className="font-semibold text-foreground">{c.client_name}</TableCell>
                    <TableCell className="text-muted-foreground">{c.email ?? '—'}</TableCell>
                    <TableCell className="text-right font-medium text-foreground">{c.overdue_count}</TableCell>
                    <TableCell className="text-right font-semibold text-destructive">
                      <Money value={c.overdue_total} />
                    </TableCell>
                    <TableCell className="text-right">
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold border ${
                        c.days_overdue > 90
                          ? 'bg-destructive/10 text-destructive border-destructive/20'
                          : c.days_overdue > 30
                          ? 'bg-warning/10 text-warning border-warning/20'
                          : 'bg-warning/10 text-warning border-warning/20'
                      }`}>
                        {c.days_overdue} dias
                      </span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
      {confirmDialog}
    </div>
  );
}
