import { useMemo, useRef, useState, type ChangeEvent, type KeyboardEvent } from 'react';
import { toast } from 'sonner';
import { useQuery } from '@tanstack/react-query';
import {
  Globe, FileText, CheckCircle2, Clock,
  AlertTriangle, Coins, Bell, Loader2, LogOut, Upload, Download, Inbox,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { EmptyState, ErrorState, MetricCard } from '@/components/ui/OperationalStates';
import { Skeleton } from '@/components/ui/LoadingSkeleton';
import { formatarDocumento } from '@/lib/auth';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { BADGE_TONES } from '@/components/ui/Badge';
import { useAuthStore } from '@/stores/authStore';
import {
  fetchMyPortal, isAwaitingClient, portalDocumentPhase, resendReason, useUploadMyDocument,
  type PortalDocumentPhase, type PortalPreviewDocument,
} from '@/features/portal/api';
import { getApiErrorMessage } from '@/lib/api';
import { PORTAL_LOGIN } from '@/features/portal/access';
import { cn } from '@/lib/utils';

// ---------------------------------------------------------------------------
// Portal do cliente final — a tela que o cliente vê depois do link mágico.
// Só leitura: os dados vêm de /portal/my-overview, que o backend resolve pelo
// usuário logado (o cliente nunca escolhe qual cliente ver).
// ---------------------------------------------------------------------------

const PORTAL_TABS = [
  { key: 'overview', label: 'Visão Geral', icon: Globe },
  { key: 'documents', label: 'Documentos', icon: FileText },
  { key: 'guides', label: 'Guias', icon: Coins },
  { key: 'pending', label: 'Pendências', icon: Bell },
] as const;

type PortalTab = typeof PORTAL_TABS[number]['key'];

const MONTH_LABELS = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'];

function competenceLabel(competence: string | null | undefined): string {
  if (!competence || competence.length < 7) return '—';
  const month = Number(competence.slice(5, 7));
  return `${MONTH_LABELS[month - 1] ?? competence}/${competence.slice(0, 4)}`;
}

/** O que cada fase do documento quer dizer, em palavras do cliente. */
const PHASE_INFO: Record<PortalDocumentPhase, { label: string; tone: keyof typeof BADGE_TONES; help: string }> = {
  resend: { label: 'Enviar de novo', tone: 'danger', help: 'Seu escritório conferiu e pediu o arquivo de novo.' },
  awaiting: { label: 'Aguardando envio', tone: 'warning', help: 'Seu escritório pediu este documento.' },
  review: { label: 'Em análise', tone: 'info', help: 'Recebido. Seu escritório está conferindo o arquivo.' },
  done: { label: 'Conferido', tone: 'success', help: 'Seu escritório conferiu este documento.' },
};

const PHASE_ICON_TONE: Record<PortalDocumentPhase, string> = {
  resend: 'bg-destructive/10 text-destructive',
  awaiting: 'bg-warning/10 text-warning',
  review: 'bg-info/10 text-info',
  done: 'bg-success/10 text-success',
};

/** Abas acessíveis: setas, Home e End movem o foco e a seleção (PRT-02). */
function tabId(key: PortalTab) {
  return `portal-tab-${key}`;
}
function panelId(key: PortalTab) {
  return `portal-panel-${key}`;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(w => w[0]!.toUpperCase())
    .join('');
}

/** Mesmo filtro do backend (operations._DOC_UPLOAD_EXTS). */
const UPLOAD_ACCEPT = '.pdf,.png,.jpg,.jpeg,.xml,.ofx,.csv,.txt,.xls,.xlsx,.doc,.docx,.zip';

export function PortalDashboardPage() {
  const [activeTab, setActiveTab] = useState<PortalTab>('overview');
  const logout = useAuthStore((state) => state.logout);
  const upload = useUploadMyDocument();
  const fileInput = useRef<HTMLInputElement>(null);
  // Pedido que receberá o próximo arquivo escolhido (null = envio avulso).
  const uploadTarget = useRef<PortalPreviewDocument | null>(null);
  const [uploadingId, setUploadingId] = useState<string | null>(null);

  const pickFile = (doc: PortalPreviewDocument | null) => {
    uploadTarget.current = doc;
    if (fileInput.current) {
      fileInput.current.value = '';
      fileInput.current.click();
    }
  };

  const onFileChosen = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const target = uploadTarget.current;
    setUploadingId(target?.id ?? 'free');
    try {
      await upload.mutateAsync({
        file,
        ...(target ? { requestId: target.id, kind: target.kind } : {}),
      });
      toast.success(
        target
          ? `"${target.name}" enviado. Seu escritório vai conferir.`
          : 'Documento enviado. Seu escritório vai conferir.',
      );
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível enviar o arquivo. Tente novamente.'));
    } finally {
      setUploadingId(null);
    }
  };

  const onTabKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    const keys = PORTAL_TABS.map(t => t.key);
    const i = keys.indexOf(activeTab);
    let next: number | null = null;
    if (e.key === 'ArrowRight') next = (i + 1) % keys.length;
    else if (e.key === 'ArrowLeft') next = (i - 1 + keys.length) % keys.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = keys.length - 1;
    if (next === null) return;
    e.preventDefault();
    const key = keys[next]!;
    setActiveTab(key);
    document.getElementById(tabId(key))?.focus();
  };

  const { data: portal, isLoading, error, refetch } = useQuery({
    queryKey: ['portal-my-overview'],
    queryFn: fetchMyPortal,
  });

  const pendingDocuments = useMemo(
    () => (portal?.documents ?? []).filter(isAwaitingClient).length,
    [portal?.documents],
  );
  const openGuides = useMemo(
    () => (portal?.guides ?? []).filter(g => !['paid', 'paga'].includes(g.status)).length,
    [portal?.guides],
  );
  const pendencies = portal?.pendencies ?? [];

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-3 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2">
            <Globe className="h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
            <div className="min-w-0">
              {/* PRT-01: o cliente vê de quem é o portal (o escritório), não só a marca. */}
              <p className="truncate text-sm font-semibold text-foreground">
                {portal?.office?.name ?? 'Portal do cliente'}
              </p>
              <p className="text-xs text-muted-foreground">
                {portal?.office?.name ? 'Portal do cliente' : 'Seu escritório contábil'}
              </p>
            </div>
          </div>
          <Button variant="outline" size="sm" onClick={() => logout(PORTAL_LOGIN)}>
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            Sair
          </Button>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 px-4 py-6">
        {isLoading ? (
          <div className="space-y-6" role="status" aria-label="Carregando seus dados">
            <div className="flex items-center gap-3">
              <Skeleton className="h-12 w-12 rounded-full" />
              <div className="space-y-2">
                <Skeleton className="h-6 w-48" />
                <Skeleton className="h-4 w-36" />
              </div>
            </div>
            <Skeleton className="h-10 w-full" />
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[0, 1, 2, 3].map(i => <Skeleton key={i} className="h-24" />)}
            </div>
          </div>
        ) : error || !portal ? (
          <ErrorState
            title="Não foi possível carregar seus dados."
            description="Tente de novo. Se continuar, fale com o seu escritório contábil."
            onRetry={() => void refetch()}
          />
        ) : (
          <>
            <div className="flex items-center gap-3">
              <div
                className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold text-primary"
                aria-hidden="true"
              >
                {initials(portal.client.name)}
              </div>
              <div className="min-w-0">
                <h1 className="truncate text-2xl font-semibold tracking-tight text-foreground">
                  {portal.client.name}
                </h1>
                <p className="font-mono text-sm tabular-nums text-muted-foreground">
                  {portal.client.document ? formatarDocumento(portal.client.document) : 'Sem CNPJ/CPF cadastrado'}
                </p>
              </div>
            </div>

            <div className="flex gap-1 overflow-x-auto border-b border-border" role="tablist" aria-label="Seções do portal">
              {PORTAL_TABS.map(tab => (
                <button
                  key={tab.key}
                  id={tabId(tab.key)}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab.key}
                  aria-controls={panelId(tab.key)}
                  tabIndex={activeTab === tab.key ? 0 : -1}
                  onClick={() => setActiveTab(tab.key)}
                  onKeyDown={onTabKeyDown}
                  className={cn(
                    'flex min-h-10 items-center gap-1.5 whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                    activeTab === tab.key
                      ? 'border-primary text-primary'
                      : 'border-transparent text-muted-foreground hover:text-foreground',
                  )}
                >
                  <tab.icon className="h-3.5 w-3.5" aria-hidden="true" />
                  {tab.label}
                  {tab.key === 'pending' && pendencies.length > 0 && (
                    <span className="ml-1 rounded-full bg-destructive/10 px-1.5 text-xs font-semibold text-destructive">
                      {pendencies.length}
                      <span className="sr-only"> em aberto</span>
                    </span>
                  )}
                </button>
              ))}
            </div>

            {activeTab === 'overview' && (
              <div className="space-y-4" role="tabpanel" id={panelId('overview')} aria-labelledby={tabId('overview')} tabIndex={0}>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <MetricCard
                    title="Fechamento"
                    value={portal.closing ? `${portal.closing.score}%` : '—'}
                    icon={<CheckCircle2 className="h-4 w-4" />}
                    variant={portal.closing && portal.closing.score >= 80 ? 'success' : 'warning'}
                    subtitle={portal.closing ? competenceLabel(portal.closing.competence) : 'Sem fechamento'}
                  />
                  <MetricCard title="Documentos pendentes" value={pendingDocuments} icon={<FileText className="h-4 w-4" />} variant={pendingDocuments > 0 ? 'warning' : 'default'} />
                  <MetricCard title="Ações necessárias" value={pendencies.length} icon={<Bell className="h-4 w-4" />} variant={pendencies.length > 0 ? 'danger' : 'default'} />
                  <MetricCard title="Guias em aberto" value={openGuides} icon={<Coins className="h-4 w-4" />} variant={openGuides > 0 ? 'warning' : 'default'} />
                </div>

                {portal.closing ? (
                  <div className="rounded-lg border border-border bg-card p-5">
                    <h3 className="mb-3 text-sm font-semibold text-foreground">
                      Situação do fechamento — {competenceLabel(portal.closing.competence)}
                    </h3>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className={cn(
                          'h-full w-full origin-left rounded-full transition-transform duration-base ease-standard',
                          portal.closing.score >= 80 ? 'bg-success' : portal.closing.score >= 50 ? 'bg-warning' : 'bg-destructive',
                        )}
                        style={{ transform: `scaleX(${portal.closing.score / 100})` }}
                      />
                    </div>
                    <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
                      <span>{portal.closing.score}% concluído</span>
                      <StatusBadge status={portal.closing.status} />
                    </div>
                  </div>
                ) : (
                  <div className="rounded-lg border border-border bg-card p-5 text-sm text-muted-foreground">
                    Seu escritório ainda não iniciou o fechamento do mês.
                  </div>
                )}
              </div>
            )}

            {activeTab === 'documents' && (
              <div className="space-y-3" role="tabpanel" id={panelId('documents')} aria-labelledby={tabId('documents')} tabIndex={0}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm text-muted-foreground">
                    Documentos pedidos pelo seu escritório e os que você já enviou.
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5"
                    disabled={upload.isPending}
                    onClick={() => pickFile(null)}
                  >
                    {uploadingId === 'free' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                    Enviar outro documento
                  </Button>
                </div>
                {portal.documents.length === 0 ? (
                  <EmptyState
                    icon={Inbox}
                    title="Nenhum documento por aqui"
                    description="Quando o seu escritório pedir um documento, ele aparece nesta lista."
                  />
                ) : (
                  portal.documents.map(doc => {
                    const awaiting = isAwaitingClient(doc);
                    const phase = portalDocumentPhase(doc);
                    const info = PHASE_INFO[phase];
                    return (
                      <div
                        key={`${doc.kind}-${doc.id}`}
                        className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-4"
                      >
                        <div className={cn(
                          'flex h-8 w-8 shrink-0 items-center justify-center rounded-full',
                          PHASE_ICON_TONE[phase],
                        )}>
                          {phase === 'done' ? <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                            : phase === 'resend' ? <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                              : <Clock className="h-4 w-4" aria-hidden="true" />}
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-foreground">{doc.name}</p>
                          <p className="text-xs text-muted-foreground">
                            {doc.competence && `Competência ${competenceLabel(doc.competence)} · `}
                            {doc.requestedAt &&
                              `${awaiting ? 'Pedido em' : 'Registrado em'} ${new Date(doc.requestedAt).toLocaleDateString('pt-BR')}`}
                          </p>
                          <p className="mt-0.5 text-xs text-muted-foreground">{info.help}</p>
                          {phase === 'resend' && resendReason(doc.notes) && (
                            <p className="mt-0.5 text-xs font-medium text-destructive">
                              Motivo: {resendReason(doc.notes)}
                            </p>
                          )}
                          {phase === 'awaiting' && doc.notes && (
                            <p className="mt-0.5 text-xs text-muted-foreground">{doc.notes}</p>
                          )}
                        </div>
                        <span className={cn(
                          'inline-flex items-center whitespace-nowrap rounded-sm border px-2 py-0.5 text-xs font-medium',
                          BADGE_TONES[info.tone],
                        )}>
                          {info.label}
                        </span>
                        {doc.canUpload ? (
                          <Button
                            size="sm"
                            className="gap-1.5"
                            disabled={upload.isPending}
                            onClick={() => pickFile(doc)}
                          >
                            {uploadingId === doc.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                            {phase === 'resend' ? 'Enviar de novo' : 'Enviar arquivo'}
                          </Button>
                        ) : doc.fileUrl ? (
                          <a href={doc.fileUrl} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted">
                              <Download className="h-3.5 w-3.5" />
                              Baixar
                            </a>
                        ) : null}
                      </div>
                    );
                  })
                )}
                <input
                  ref={fileInput}
                  type="file"
                  accept={UPLOAD_ACCEPT}
                  className="hidden"
                  aria-label="Escolher arquivo para enviar"
                  onChange={e => void onFileChosen(e)}
                />
                <p className="text-xs text-muted-foreground">
                  Aceitamos PDF, imagens, planilhas, XML, OFX e ZIP de até 20 MB.
                </p>
              </div>
            )}

            {activeTab === 'guides' && (
              <div className="space-y-3" role="tabpanel" id={panelId('guides')} aria-labelledby={tabId('guides')} tabIndex={0}>
                <p className="text-sm text-muted-foreground">Guias de pagamento geradas para você.</p>
                {portal.guides.length === 0 ? (
                  <EmptyState
                    icon={Coins}
                    title="Nenhuma guia por aqui"
                    description="As guias de pagamento que o seu escritório gerar aparecem nesta lista."
                  />
                ) : (
                  portal.guides.map(guide => (
                    <div key={guide.id} className="flex items-center gap-3 rounded-lg border border-border bg-card p-4">
                      <div className="flex-1">
                        <div className="flex items-center gap-2">
                          <p className="text-sm font-medium text-foreground">{guide.type}</p>
                          <StatusBadge status={guide.status} />
                        </div>
                        <p className="text-xs text-muted-foreground">
                          {competenceLabel(guide.competence)}
                          {guide.due && ` · Vencimento: ${new Date(guide.due).toLocaleDateString('pt-BR')}`}
                        </p>
                      </div>
                      <p className="text-sm font-semibold tabular-nums text-foreground">
                        {guide.value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}
                      </p>
                      {guide.pdf_url && (
                        <a href={guide.pdf_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted">
                            <Download className="h-3.5 w-3.5" />
                            Guia
                          </a>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {activeTab === 'pending' && (
              <div className="space-y-3" role="tabpanel" id={panelId('pending')} aria-labelledby={tabId('pending')} tabIndex={0}>
                <p className="text-sm text-muted-foreground">Pendências em aberto com o seu escritório.</p>
                {pendencies.length === 0 ? (
                  <EmptyState
                    icon={CheckCircle2}
                    title="Nenhuma pendência em aberto"
                    description="Tudo em dia com o seu escritório."
                  />
                ) : (
                  pendencies.map(p => (
                    <div key={p.id} className="flex items-center gap-3 rounded-lg border border-warning/20 bg-warning/5 p-4">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />
                      <div className="flex-1">
                        <p className="text-sm font-medium text-foreground">{p.title}</p>
                        {p.deadline && (
                          <p className="text-xs text-muted-foreground">
                            Prazo: {new Date(p.deadline).toLocaleDateString('pt-BR')}
                          </p>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

export default PortalDashboardPage;
