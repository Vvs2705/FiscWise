'use client';
import { useState, useEffect, useMemo } from 'react';
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { getApiErrorMessage } from '@/lib/api';
import { Plus, Trash2, LayoutGrid, List, Search, Bell, Fingerprint, AlertTriangle, Clock, KeyRound } from 'lucide-react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { Card, CardContent, CertificateCard } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Dialog } from '@/components/ui/Dialog';
import { FormField } from '@/components/ui/FormField';
import { PageHeader } from '@/components/ui/PageHeader';
import { MetricCard } from '@/components/ui/OperationalStates';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { EmptyState, ErrorState, LoadingCards } from '@/components/ui/StateViews';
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
  useCertificates,
  useCreateCertificate,
  useDeleteCertificate,
  type CertificateCreate,
  type CertificateStatus,
} from '@/lib/hooks/useOperations';
import { SyncRowMarker } from '@/components/SyncRowMarker';
import { CofreCertificados } from '@/features/invoices/components/CofreCertificados';
import { describeClientEmailResult, useCertExpiryWarning } from '@/lib/hooks/useNotifications';
import { certificateExpiryCounts, expiresWithin } from '@/lib/certificateExpiry';
import { cn } from '@/lib/utils';

const schema = z.object({
  client_id: z.string().min(1, 'Selecione um cliente'),
  label: z.string().min(2, 'O rótulo precisa ter ao menos 2 caracteres'),
  certificate_type: z.enum(['A1', 'A3', 'NF-e', 'NFS-e', 'CT-e', 'Outros']),
  valid_from: z.string().optional(),
  valid_until: z.string().min(1, 'Informe a data de vencimento'),
  status: z.enum(['valid', 'expiring', 'expired', 'revoked']),
  notes: z.string().optional(),
});

type FormValues = z.infer<typeof schema>;

const statusLabel: Record<CertificateStatus, string> = {
  valid: 'Em dia',
  expiring: 'Vencendo',
  expired: 'Vencido',
  revoked: 'Revogado',
};

const statusVariant: Record<CertificateStatus, 'success' | 'warning' | 'error' | 'default'> = {
  valid: 'success',
  expiring: 'warning',
  expired: 'error',
  revoked: 'default',
};

/** Dias até o vencimento a partir de uma data ISO (AAAA-MM-DD). */
function daysUntil(dateStr: string): number {
  const now = new Date();
  now.setHours(0, 0, 0, 0);
  const target = new Date(`${dateStr}T00:00:00`);
  return Math.round((target.getTime() - now.getTime()) / (1000 * 60 * 60 * 24));
}

function urgencyVariant(days: number): 'success' | 'warning' | 'error' {
  if (days <= 15) return 'error';
  if (days <= 30) return 'warning';
  return 'success';
}

type Aba = 'cofre' | 'vencimentos';

const ABAS: { id: Aba; label: string }[] = [
  { id: 'cofre', label: 'Cofre A1' },
  { id: 'vencimentos', label: 'Vencimentos' },
];

export function CertificatesPage() {
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const [open, setOpen] = useState(false);
  const aba: Aba = searchParams.get('aba') === 'vencimentos' ? 'vencimentos' : 'cofre';
  const setAba = (next: Aba) => {
    const params = new URLSearchParams(searchParams);
    if (next === 'cofre') params.delete('aba');
    else params.set('aba', next);
    setSearchParams(params, { replace: true });
  };

  useEffect(() => {
    if ((location.state as { openCreate?: boolean } | null)?.openCreate) {
      setSearchParams({ aba: 'vencimentos' }, { replace: true });
      setOpen(true);
      window.history.replaceState({}, '');
    }
  }, [location.state, setSearchParams]);
  const [search, setSearch] = useState('');
  const [selectedClient, setSelectedClient] = useState('');
  const [selectedStatus, setSelectedStatus] = useState('');
  const [selectedType, setSelectedType] = useState('');
  const [selectedWindow, setSelectedWindow] = useState('');
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');

  const { data: certificates, isLoading, isError, refetch } = useCertificates();
  const { data: clients } = useClients();
  const createMutation = useCreateCertificate();
  const deleteMutation = useDeleteCertificate();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { certificate_type: 'A1', status: 'valid' },
  });

  async function onSubmit(values: FormValues) {
    const payload: CertificateCreate = {
      ...values,
      valid_from: values.valid_from === '' ? undefined : values.valid_from,
    };
    try {
      await createMutation.mutateAsync(payload);
      toast.success('Vencimento registrado');
      reset();
      setOpen(false);
    } catch {
      toast.error('Não foi possível registrar o vencimento. Tente de novo.');
    }
  }

  const { confirm, confirmDialog } = useConfirm();

  async function handleDelete(id: string, label: string) {
    const ok = await confirm({
      title: `Excluir o certificado "${label}"?`,
      description: 'Ele fica marcado como revogado e sai dos avisos de vencimento.',
      confirmLabel: 'Excluir certificado',
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteMutation.mutateAsync(id);
      toast.success('Certificado revogado');
    } catch {
      toast.error('Não foi possível excluir o certificado.');
    }
  }

  const certWarning = useCertExpiryWarning();
  const handleWarnClient = (
    clientId: string,
    clientName: string,
    certLabel: string,
    daysLeft: number,
  ) => async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (certWarning.isPending) return;
    const toastId = toast.loading(`Enviando aviso de vencimento para ${clientName}...`);
    try {
      const result = await certWarning.mutateAsync({
        client_id: clientId,
        client_name: clientName,
        cert_label: certLabel,
        days_until_expiry: daysLeft,
      });
      const t = describeClientEmailResult(result);
      toast[t.kind](t.message, { id: toastId });
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Erro ao enviar aviso.'), { id: toastId });
    }
  };

  const total = certificates?.length ?? 0;
  // CER-01: até 15 dias é crítico (vermelho); de 16 a 30 dias, atenção (âmbar).
  const expiryCounts = useMemo(() => certificateExpiryCounts(certificates ?? []), [certificates]);

  const debouncedSearch = useDebouncedValue(search);
  const filteredCertificates = useMemo(() => {
    const query = debouncedSearch.toLowerCase();
    return (certificates ?? []).filter((cert) => {
      const client = clients?.find((c) => c.id === cert.client_id);
      const clientName = client?.name?.toLowerCase() || '';
      const label = cert.label?.toLowerCase() || '';

      const matchesSearch = clientName.includes(query) || label.includes(query);
      const matchesClient = !selectedClient || cert.client_id === selectedClient;
      const matchesStatus = !selectedStatus || cert.status === selectedStatus;
      const matchesType = !selectedType || cert.certificate_type === selectedType;
      const matchesWindow = !selectedWindow || expiresWithin(cert.valid_until, Number(selectedWindow));

      return matchesSearch && matchesClient && matchesStatus && matchesType && matchesWindow;
    });
  }, [certificates, clients, debouncedSearch, selectedClient, selectedStatus, selectedType, selectedWindow]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Certificados"
        subtitle="Guarde o A1 no cofre para emitir NFS-e e acompanhe o vencimento de todos os certificados dos clientes."
        icon={<Fingerprint className="h-5 w-5" />}
      />

      <div role="tablist" aria-label="Seções de certificados" className="flex gap-1 border-b border-border">
        {ABAS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            id={`aba-${item.id}`}
            aria-selected={aba === item.id}
            aria-controls={`painel-${item.id}`}
            onClick={() => setAba(item.id)}
            className={cn(
              '-mb-px border-b-2 px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              aba === item.id
                ? 'border-primary text-foreground'
                : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {item.label}
          </button>
        ))}
      </div>

      {aba === 'cofre' ? (
        <div role="tabpanel" id="painel-cofre" aria-labelledby="aba-cofre" className="space-y-4">
          <p className="text-sm text-muted-foreground">
            O A1 fica cifrado no cofre e é usado só para emitir NFS-e. Para acompanhar o vencimento de
            certificados A3 ou de outros sistemas, use a aba Vencimentos.
          </p>
          <CofreCertificados />
        </div>
      ) : (
      <div role="tabpanel" id="painel-vencimentos" aria-labelledby="aba-vencimentos" className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <p className="text-sm text-muted-foreground">
          Registro de vencimento de qualquer certificado (A1, A3, por sistema), com aviso ao cliente por e-mail.
          Não serve para emitir notas: para isso, envie o A1 na aba Cofre A1.
        </p>
        <Button onClick={() => setOpen(true)} size="sm" className="shrink-0 gap-1.5">
          <Plus className="h-4 w-4" aria-hidden="true" />
          Registrar vencimento
        </Button>
      </div>

      {isError && <ErrorState message="Não foi possível carregar os certificados." onRetry={() => refetch()} />}

      {/* KPIs */}
      <div className="grid gap-4 sm:grid-cols-3">
        <MetricCard
          title="Certificados acompanhados"
          value={isLoading ? '…' : total}
          icon={<KeyRound className="h-4 w-4" aria-hidden="true" />}
        />
        <MetricCard
          title="Vencem em até 15 dias"
          value={isLoading ? '…' : expiryCounts.within15}
          variant="danger"
          icon={<AlertTriangle className="h-4 w-4 text-destructive" aria-hidden="true" />}
        />
        <MetricCard
          title="16 a 30 dias"
          value={isLoading ? '…' : expiryCounts.from16to30}
          variant="warning"
          icon={<Clock className="h-4 w-4 text-warning" aria-hidden="true" />}
        />
      </div>

      {/* Search and Filters toolbar */}
      <Card className="p-4">
        <div className="flex flex-col lg:flex-row gap-4 justify-between lg:items-center">
          <div className="flex flex-1 flex-col sm:flex-row gap-3">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <Input
                placeholder="Buscar por cliente ou rótulo..."
                aria-label="Buscar por cliente ou rótulo"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pl-9 bg-muted/20 border-border/50 focus:border-primary/50"
              />
            </div>

            <Select
              value={selectedClient}
              onChange={(e) => setSelectedClient(e.target.value)}
              className="sm:w-[200px] bg-muted/20 border-border/50"
              aria-label="Cliente"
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
              onChange={(e) => setSelectedStatus(e.target.value)}
              className="sm:w-[150px] bg-muted/20 border-border/50"
              aria-label="Status"
            >
              <option value="">Todos os status</option>
              <option value="valid">Em dia</option>
              <option value="expiring">Vencendo</option>
              <option value="expired">Vencido</option>
              <option value="revoked">Revogado</option>
            </Select>

            <Select
              value={selectedType}
              onChange={(e) => setSelectedType(e.target.value)}
              className="sm:w-[150px] bg-muted/20 border-border/50"
              aria-label="Tipo"
            >
              <option value="">Todos os tipos</option>
              <option value="A1">A1</option>
              <option value="A3">A3</option>
              <option value="NF-e">NF-e</option>
              <option value="NFS-e">NFS-e</option>
              <option value="CT-e">CT-e</option>
              <option value="Outros">Outros</option>
            </Select>

            <Select
              value={selectedWindow}
              onChange={(e) => setSelectedWindow(e.target.value)}
              className="sm:w-[170px] bg-muted/20 border-border/50"
              aria-label="Vencimento"
            >
              <option value="">Qualquer vencimento</option>
              <option value="15">Vence em até 15 dias</option>
              <option value="30">Vence em até 30 dias</option>
              <option value="60">Vence em até 60 dias</option>
            </Select>
          </div>

          <div role="group" aria-label="Modo de exibição" className="flex items-center gap-2 self-end lg:self-auto border-t lg:border-t-0 pt-3 lg:pt-0 border-border/30">
            <button
              type="button"
              aria-label="Ver em grade"
              aria-pressed={viewMode === 'grid'}
              onClick={() => setViewMode('grid')}
              className={`p-2 rounded-lg transition-colors ${
                viewMode === 'grid'
                  ? 'bg-primary/10 text-primary border border-primary/20'
                  : 'text-muted-foreground hover:bg-muted/30 border border-transparent'
              }`}
              title="Ver em grade"
            >
              <LayoutGrid className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="Ver em lista"
              aria-pressed={viewMode === 'list'}
              onClick={() => setViewMode('list')}
              className={`p-2 rounded-lg transition-colors ${
                viewMode === 'list'
                  ? 'bg-primary/10 text-primary border border-primary/20'
                  : 'text-muted-foreground hover:bg-muted/30 border border-transparent'
              }`}
              title="Ver em lista"
            >
              <List className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </Card>

      {/* Main Content Area */}
      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <LoadingCards count={6} />
        </div>
      ) : filteredCertificates.length === 0 ? (
        <Card>
          <CardContent className="pt-6">
            <EmptyState
              title="Nenhum certificado encontrado"
              description={
                total === 0
                  ? 'Registre o vencimento dos certificados dos clientes para ver aqui quem vence primeiro.'
                  : 'Nenhum certificado atende aos filtros. Ajuste os filtros para ver os outros.'
              }
            />
          </CardContent>
        </Card>
      ) : viewMode === 'grid' ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filteredCertificates.map((cert) => {
            const client = clients?.find((c) => c.id === cert.client_id);
            const clientName = client?.name || 'Cliente não encontrado';
            const days = daysUntil(cert.valid_until);
            const isRevoked = cert.status === 'revoked';
            const displayLabel = `${clientName} - ${cert.label}${isRevoked ? ' (revogado)' : ''}`;

            return (
              <div key={cert.id} className="relative group">
                <CertificateCard
                  label={displayLabel}
                  type={cert.certificate_type}
                  expiryDate={dateBR(cert.valid_until)}
                  daysRemaining={days}
                  onWarnClient={handleWarnClient(cert.client_id, clientName, cert.label, days)}
                />
                <SyncRowMarker status={cert._sync_status} error={cert._sync_error} className="absolute bottom-4 right-4 z-10" />
                {!isRevoked && (
                  <button
                    type="button"
                    onClick={() => handleDelete(cert.id, cert.label)}
                    className={cn(
                      'absolute top-4 z-10 p-1.5 rounded-lg bg-card border border-border/50 text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors',
                      // Até 30 dias o cartão mostra o alerta no canto: o botão fica ao lado.
                      days <= 30 ? 'right-14' : 'right-4',
                    )}
                    aria-label={`Excluir certificado ${cert.label}`}
                    title={`Excluir certificado ${cert.label}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Cliente e rótulo</TableHead>
              <TableHead>Tipo</TableHead>
              <TableHead>Emissão</TableHead>
              <TableHead>Vencimento</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Prazo</TableHead>
              <TableHead className="text-right">Ações</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredCertificates.map((cert) => {
              const client = clients?.find((c) => c.id === cert.client_id);
              const clientName = client?.name || 'Cliente não encontrado';
              const days = daysUntil(cert.valid_until);

              return (
                <TableRow key={cert.id}>
                  <TableCell>
                    <div className="font-semibold text-foreground">{clientName}</div>
                    <div className="text-xs text-muted-foreground">
                      {cert.label}
                      <SyncRowMarker status={cert._sync_status} error={cert._sync_error} className="ml-1.5" />
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge className="bg-muted/50 text-foreground border-border/30">
                      {cert.certificate_type}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {cert.valid_from ? dateBR(cert.valid_from) : '—'}
                  </TableCell>
                  <TableCell className="font-medium text-foreground">
                    {dateBR(cert.valid_until)}
                  </TableCell>
                  <TableCell>
                    <Badge variant={statusVariant[cert.status]}>
                      {statusLabel[cert.status]}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant={urgencyVariant(days)}>
                      {days > 0 ? `${days} dias` : days === 0 ? 'Vence hoje' : 'Vencido'}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-2">
                      {days <= 30 && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={handleWarnClient(cert.client_id, clientName, cert.label, days)}
                          className="h-8 text-xs text-primary hover:text-primary hover:bg-primary/10 gap-1.5"
                          title="Avisar cliente por e-mail"
                          aria-label={`Avisar ${clientName} por e-mail sobre ${cert.label}`}
                        >
                          <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Avisar</span>
                        </Button>
                      )}
                      {cert.status !== 'revoked' && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleDelete(cert.id, cert.label)}
                          className="h-8 text-xs text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                          title={`Excluir certificado ${cert.label}`}
                          aria-label={`Excluir certificado ${cert.label}`}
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

      </div>
      )}

      {confirmDialog}

      {/* Formulário de registro de vencimento */}
      <Dialog open={open} onClose={() => setOpen(false)} title="Registrar vencimento">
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

          <FormField label="Rótulo" htmlFor="label" error={errors.label?.message} required>
            <Input id="label" placeholder="Ex: Cert A1 - Empresa XYZ 2026" {...register('label')} />
          </FormField>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Tipo" htmlFor="certificate_type" required>
              <Select id="certificate_type" {...register('certificate_type')}>
                <option value="A1">A1</option>
                <option value="A3">A3</option>
                <option value="NF-e">NF-e</option>
                <option value="NFS-e">NFS-e</option>
                <option value="CT-e">CT-e</option>
                <option value="Outros">Outros</option>
              </Select>
            </FormField>

            <FormField label="Status" htmlFor="status" required>
              <Select id="status" {...register('status')}>
                <option value="valid">Em dia</option>
                <option value="expiring">Vencendo</option>
                <option value="expired">Vencido</option>
                <option value="revoked">Revogado</option>
              </Select>
            </FormField>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Data de emissão" htmlFor="valid_from" error={errors.valid_from?.message}>
              <Input id="valid_from" type="date" {...register('valid_from')} />
            </FormField>
            <FormField label="Data de vencimento" htmlFor="valid_until" error={errors.valid_until?.message} required>
              <Input id="valid_until" type="date" {...register('valid_until')} />
            </FormField>
          </div>

          <FormField label="Observações" htmlFor="notes" error={errors.notes?.message}>
            <Input id="notes" placeholder="Número de série, informações adicionais..." {...register('notes')} />
          </FormField>

          <div className="flex justify-end gap-3 pt-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              Cancelar
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? 'Salvando...' : 'Salvar vencimento'}
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}
