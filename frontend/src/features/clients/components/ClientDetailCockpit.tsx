import { useState, useEffect, useMemo, useCallback } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import {
  User,
  Users,
  FileText,
  ClipboardList,
  Receipt,
  Key,
  DollarSign,
  Calendar,
  Lock,
  Plus,
  Trash2,
  Edit2,
  Upload,
  FileDown,
  CheckCircle,
  Save,
  Sparkles,
  AlertTriangle,
  MessageSquare,
  Printer,
  Activity,
  RefreshCw,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getApiErrorMessage } from '@/lib/api';
import { Button, buttonVariants } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Badge } from '@/components/ui/Badge';
import { FormField } from '@/components/ui/FormField';
import { Card } from '@/components/ui/Card';
import { ProgressRing } from '@/components/ui/ProgressRing';
import { FiscalTimeline, TimelineItem } from '@/components/ui/FiscalTimeline';
import { ClientStatusReportModal } from './ClientStatusReportModal';
import { ClientWhatsAppWidget } from './ClientWhatsAppWidget';
import { isFeatureEnabled } from '@/lib/featureFlags';
import { PortalAccessButton } from '@/features/portal/PortalAccessButton';
import {
  useFiscalMonitorStatus,
  useSyncFiscalMonitor,
} from '@/lib/hooks/useFiscalMonitor';
import { formatOption, formatRegistryDate, registryBadge } from '@/lib/fiscalRegistry';
import { EmptyState } from '@/components/ui/EmptyState';
import {
  useUpdateClient,
  usePartners,
  useCreatePartner,
  useUpdatePartner,
  useDeletePartner,
  useCompanyDocuments,
  useClientDocuments,
  useCreateCompanyDocument,
  useDeleteCompanyDocument,
  useGenerateClientAiSummary,
  useUploadDocument,
  useDasPayments,
  usePayDas,
  useDeadlines,
  useDeleteDeadline,
  useCertificates,
  useClientBillingConfig,
  useUpdateClientBillingConfig,
  useClientBillingHistory,
  useClients,
  useUpdateReceivable,
  dateBR,
  type ClientBillingHistoryItem,
  type CompanyPartner,
  type CompanyDocument,
  type DasPayment,
  type DeadlineItem,
  type DigitalCertificate,
  type ClientStatus
} from '@/lib/hooks/useOperations';
import { SyncRowMarker } from '@/components/SyncRowMarker';
import { OFFLINE_SERVER_NOTICE, useOnlineOnly } from '@/lib/offline/hooks';
import {
  buildClientAiSummaryView,
  buildDocumentAiView,
  type ClientAiSummary,
} from '@/lib/aiDocuments';
import { describeClientEmailResult, useSendClientReminder } from '@/lib/hooks/useNotifications';
import { daysUntilLocal } from '@/lib/dates';
import { formatBRL, maskBRLInput, parseBRL } from '@/lib/format';
import { useConfirm } from '@/components/ui/ConfirmDialog';

interface ClientDetailCockpitProps {
  clientId: string;
  onClose?: () => void;
}

const DOCUMENT_TYPES = [
  { value: 'cnpj', label: 'CNPJ' },
  { value: 'contrato_social', label: 'Contrato Social' },
  { value: 'inscricao_municipal', label: 'Inscrição Municipal' },
  { value: 'inscricao_estadual', label: 'Inscrição Estadual' },
  { value: 'alvara_funcionamento', label: 'Alvará de Funcionamento' },
  { value: 'licenca_sanitaria', label: 'Licença Sanitária' },
  { value: 'cnes', label: 'CNES' },
  { value: 'alvara_bombeiros', label: 'Alvará do Corpo de Bombeiros' },
  { value: 'cro_juridico', label: 'CRO Jurídico' },
];

const docTypeLabel = (val: string) => {
  return DOCUMENT_TYPES.find((d) => d.value === val)?.label || val.toUpperCase();
};

const clientSchema = z.object({
  name: z.string().min(2, 'Nome deve ter ao menos 2 caracteres'),
  document: z.string().optional(),
  entity_type: z.enum(['pj', 'pf']),
  tax_regime: z.string().optional(),
  email: z.string().email('E-mail inválido').optional().or(z.literal('')),
  phone: z.string().optional(),
  municipal_registration: z.string().optional(),
  state_registration: z.string().optional(),
  status: z.enum(['active', 'inactive', 'onboarding']),
  notes: z.string().optional(),
  responsible_name: z.string().optional(),
  responsible_cpf: z.string().optional(),
  responsible_address: z.string().optional(),
  responsible_phone: z.string().optional(),
  responsible_email: z.string().email('E-mail inválido').optional().or(z.literal('')),
});

type ClientFormValues = z.infer<typeof clientSchema>;

const partnerSchema = z.object({
  name: z.string().min(1, 'Nome do sócio é obrigatório'),
  cpf: z.string().min(11, 'CPF deve ter no mínimo 11 dígitos'),
  participation_percentage: z.number().min(0).max(100),
  entry_date: z.string().optional(),
  status: z.string().default('active'),
  notes: z.string().optional(),
});

type PartnerFormValues = z.infer<typeof partnerSchema>;
type MessageTemplate = 'das' | 'documentos' | 'certificado' | 'personalizado';

const statusLabel: Record<ClientStatus, string> = {
  active: 'Ativo',
  inactive: 'Inativo',
  onboarding: 'Em implantação',
};

const statusVariant: Record<ClientStatus, 'success' | 'warning' | 'default'> = {
  active: 'success',
  inactive: 'default',
  onboarding: 'warning',
};

export function ClientDetailCockpit({ clientId, onClose }: ClientDetailCockpitProps) {
  const { confirm, confirmDialog } = useConfirm();
  const [activeTab, setActiveTab] = useState<
    'resumo' | 'socios' | 'documentos' | 'obrigacoes' | 'guias' | 'certificados' | 'monitor_fiscal' | 'financeiro' | 'comunicacao' | 'historico' | 'notas'
  >('resumo');

  const { data: clients } = useClients();
  const client = useMemo(() => clients?.find((c) => c.id === clientId) ?? null, [clients, clientId]);

  const [partnerToEdit, setPartnerToEdit] = useState<CompanyPartner | null>(null);
  const [showPartnerForm, setShowPartnerForm] = useState(false);
  const [selectedDocType, setSelectedDocType] = useState('cnpj');
  const [docExpiration, setDocExpiration] = useState('');
  const [docNotes, setDocNotes] = useState('');
  const [uploadingFile, setUploadingFile] = useState(false);
  const [clientAiSummary, setClientAiSummary] = useState<ClientAiSummary | null>(null);

  // Communication & Report states
  const [isReportOpen, setIsReportOpen] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState<MessageTemplate>('das');
  const [composedMessage, setComposedMessage] = useState('');
  const sendReminder = useSendClientReminder();
  const sendingEmail = sendReminder.isPending;

  // Queries
  const updateClientMutation = useUpdateClient();
  const { data: partners = [], refetch: refetchPartners } = usePartners(clientId);
  const createPartnerMutation = useCreatePartner(clientId);
  const updatePartnerMutation = useUpdatePartner(clientId);
  const deletePartnerMutation = useDeletePartner(clientId);

  const { data: companyDocs = [], refetch: refetchDocs } = useCompanyDocuments(clientId);
  const { data: parsedClientDocs = [], isLoading: isLoadingParsedDocs } = useClientDocuments(clientId);
  const createDocMutation = useCreateCompanyDocument(clientId);
  const deleteDocMutation = useDeleteCompanyDocument(clientId);
  const generateAiSummaryMutation = useGenerateClientAiSummary();
  const uploadFileMutation = useUploadDocument();
  const onlineOnly = useOnlineOnly();

  const { data: dasPayments = [], refetch: refetchDas } = useDasPayments(clientId);
  const payDasMutation = usePayDas();

  const { data: deadlines = [], refetch: refetchDeadlines } = useDeadlines();
  const deleteDeadlineMutation = useDeleteDeadline();
  
  const { data: certificates = [] } = useCertificates();

  // Fiscal Monitor Queries & Mutations
  const { data: monitorSummary, refetch: refetchMonitor } = useFiscalMonitorStatus(clientId);
  const syncMonitorMutation = useSyncFiscalMonitor(clientId);

  const { data: billingConfig } = useClientBillingConfig(clientId);
  const updateBillingConfigMutation = useUpdateClientBillingConfig();
  const { data: billingHistory = [] } = useClientBillingHistory(clientId);
  const updateReceivableMutation = useUpdateReceivable();

  const clientDeadlines = useMemo(() => {
    // Prazo excluído vira `cancelled` (exclusão lógica) e sai da lista do cliente.
    return deadlines.filter((d) => d.client_id === clientId && d.status !== 'cancelled');
  }, [deadlines, clientId]);

  const clientCertificates = useMemo(() => {
    return certificates.filter((c) => c.client_id === clientId);
  }, [certificates, clientId]);

  // Hook Forms
  const {
    register: registerClient,
    handleSubmit: handleSubmitClient,
    reset: resetClient,
    formState: { errors: clientErrors, isSubmitting: isSavingClient },
  } = useForm<ClientFormValues>({
    resolver: zodResolver(clientSchema),
  });

  const {
    register: registerPartner,
    handleSubmit: handleSubmitPartner,
    reset: resetPartner,
    setValue: setPartnerValue,
    formState: { errors: partnerErrors, isSubmitting: isSavingPartner },
  } = useForm<z.input<typeof partnerSchema>, unknown, PartnerFormValues>({
    resolver: zodResolver(partnerSchema),
    defaultValues: { participation_percentage: 0, status: 'active' },
  });

  const [editBilling, setEditBilling] = useState(false);
  const [billingFee, setBillingFee] = useState<string>('');
  const [billingDay, setBillingDay] = useState<number>(5);

  useEffect(() => {
    if (billingConfig) {
      setBillingFee(maskBRLInput(billingConfig.monthly_fee ?? 0));
      setBillingDay(billingConfig.billing_day ?? 5);
    }
  }, [billingConfig]);

  // Load client values
  useEffect(() => {
    if (client) {
      resetClient({
        name: client.name,
        document: client.document || '',
        entity_type: client.entity_type,
        tax_regime: client.tax_regime || '',
        email: client.email || '',
        phone: client.phone || '',
        municipal_registration: client.municipal_registration || '',
        state_registration: client.state_registration || '',
        status: client.status,
        notes: client.notes || '',
        responsible_name: client.responsible_name || '',
        responsible_cpf: client.responsible_cpf || '',
        responsible_address: client.responsible_address || '',
        responsible_phone: client.responsible_phone || '',
        responsible_email: client.responsible_email || '',
      });
      setClientAiSummary(null);
      refetchPartners();
      refetchDocs();
      refetchDas();
      refetchDeadlines();
      refetchMonitor();
    }
  }, [client, resetClient, refetchPartners, refetchDocs, refetchDas, refetchDeadlines, refetchMonitor]);

  // Partner editor effect
  useEffect(() => {
    if (partnerToEdit) {
      setPartnerValue('name', partnerToEdit.name);
      setPartnerValue('cpf', partnerToEdit.cpf);
      setPartnerValue('participation_percentage', Number(partnerToEdit.participation_percentage));
      setPartnerValue('entry_date', partnerToEdit.entry_date || '');
      setPartnerValue('status', partnerToEdit.status);
      setPartnerValue('notes', partnerToEdit.notes || '');
      setShowPartnerForm(true);
    } else {
      resetPartner({
        name: '',
        cpf: '',
        participation_percentage: 0,
        entry_date: '',
        status: 'active',
        notes: '',
      });
    }
  }, [partnerToEdit, setPartnerValue, resetPartner]);

  // Submit client form
  async function onClientSubmit(values: ClientFormValues) {
    try {
      await updateClientMutation.mutateAsync({
        id: clientId,
        payload: {
          ...values,
          email: values.email || undefined,
          responsible_email: values.responsible_email || undefined,
        },
      });
      toast.success('Informações atualizadas com sucesso');
    } catch {
      toast.error('Erro ao atualizar informações da empresa');
    }
  }

  // Submit partner form
  async function onPartnerSubmit(values: PartnerFormValues) {
    try {
      const sanitizedPayload = {
        ...values,
        entry_date: values.entry_date === '' ? undefined : values.entry_date,
      };
      if (partnerToEdit) {
        await updatePartnerMutation.mutateAsync({
          id: partnerToEdit.id,
          payload: sanitizedPayload,
        });
        toast.success('Sócio atualizado com sucesso');
      } else {
        await createPartnerMutation.mutateAsync(sanitizedPayload);
        toast.success('Sócio cadastrado com sucesso');
      }
      setShowPartnerForm(false);
      setPartnerToEdit(null);
      resetPartner();
      refetchPartners();
    } catch {
      toast.error('Erro ao salvar sócio. Certifique-se de que o CPF é único.');
    }
  }

  // Delete partner
  async function handleDeletePartner(id: string, name: string) {
    const ok = await confirm({ title: `Remover o sócio "${name}"?`, confirmLabel: 'Remover', destructive: true });
    if (!ok) return;
    try {
      await deletePartnerMutation.mutateAsync(id);
      toast.success('Sócio removido');
      refetchPartners();
    } catch {
      toast.error('Erro ao remover sócio');
    }
  }

  // Generate AI summary
  async function handleGenerateAiSummary() {
    try {
      const summary = await generateAiSummaryMutation.mutateAsync(clientId);
      setClientAiSummary(summary);
      if (summary) {
        toast.success('Resumo de IA gerado');
      } else {
        toast.error('Resumo de IA indisponível neste plano');
      }
    } catch {
      toast.error('Erro ao gerar resumo de IA');
    }
  }

  // Upload company doc
  async function handleDocUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploadingFile(true);
    try {
      const uploadRes = await uploadFileMutation.mutateAsync(file);
      await createDocMutation.mutateAsync({
        document_type: selectedDocType,
        file_url: uploadRes.url,
        expiration_date: docExpiration || undefined,
        notes: docNotes || undefined,
      });

      toast.success('Documento enviado com sucesso');
      setDocExpiration('');
      setDocNotes('');
      refetchDocs();
    } catch {
      toast.error('Erro ao enviar documento');
    } finally {
      setUploadingFile(false);
      e.target.value = '';
    }
  }

  // Delete company doc
  async function handleDeleteDoc(id: string, type: string) {
    const ok = await confirm({
      title: `Excluir o documento "${docTypeLabel(type)}"?`,
      confirmLabel: 'Excluir',
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteDocMutation.mutateAsync(id);
      toast.success('Documento removido');
      refetchDocs();
    } catch {
      toast.error('Erro ao remover documento');
    }
  }

  // Pay DAS guide
  const handlePayDas = useCallback(async (id: string) => {
    try {
      await payDasMutation.mutateAsync(id);
      toast.success('Guia marcada como paga!');
      refetchDas();
    } catch {
      toast.error('Erro ao marcar guia como paga.');
    }
  }, [payDasMutation, refetchDas]);

  // Delete deadline
  async function handleDeleteDeadline(id: string) {
    const ok = await confirm({ title: 'Excluir este prazo?', confirmLabel: 'Excluir', destructive: true });
    if (!ok) return;
    try {
      await deleteDeadlineMutation.mutateAsync(id);
      toast.success('Prazo excluído.');
      refetchDeadlines();
    } catch {
      toast.error('Erro ao excluir prazo.');
    }
  }

  // Save billing config
  async function handleSaveBilling() {
    try {
      await updateBillingConfigMutation.mutateAsync({
        clientId,
        payload: {
          monthly_fee: parseBRL(billingFee),
          billing_day: billingDay,
        },
      });
      toast.success('Honorários atualizados!');
      setEditBilling(false);
    } catch {
      toast.error('Erro ao atualizar honorários.');
    }
  }

  // Helper date logic
  const isExpiringSoon = (expDateStr?: string | null) => {
    const diffDays = daysUntilLocal(expDateStr);
    return diffDays !== null && diffDays >= 0 && diffDays <= 30;
  };

  const isExpired = (expDateStr?: string | null) => {
    const diffDays = daysUntilLocal(expDateStr);
    return diffDays !== null && diffDays < 0;
  };

  // Build History Timeline Items
  const timelineItems = useMemo<TimelineItem[]>(() => {
    const list: TimelineItem[] = [];

    // Docs
    companyDocs.forEach((doc: CompanyDocument) => {
      list.push({
        id: `company-doc-${doc.id}`,
        title: `Upload: ${docTypeLabel(doc.document_type)}`,
        description: doc.notes || 'Documento oficial anexado na ficha.',
        date: new Date(doc.upload_date).toLocaleDateString('pt-BR'),
        type: isExpired(doc.expiration_date) ? 'error' : isExpiringSoon(doc.expiration_date) ? 'warning' : 'success',
        icon: FileText,
      });
    });

    // DAS Payments
    dasPayments.forEach((das: DasPayment) => {
      list.push({
        id: `das-${das.id}`,
        title: `DAS Competência ${das.period}`,
        description: `DAS gerado no valor de ${formatBRL(das.tax_amount)} (Vencimento: ${dateBR(das.due_date)})`,
        date: dateBR(das.due_date),
        type: das.status === 'paid' ? 'success' : das.status === 'overdue' ? 'error' : 'warning',
        icon: Receipt,
        action: das.status !== 'paid' && (
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs py-1 px-3 mt-1.5"
            onClick={() => handlePayDas(das.id)}
          >
            Confirmar Pagamento DAS
          </Button>
        ),
      });
    });

    // Deadlines
    clientDeadlines.forEach((dl: DeadlineItem) => {
      list.push({
        id: `deadline-${dl.id}`,
        title: `Prazo: ${dl.title}`,
        description: `${dl.category} - Vencimento ${dateBR(dl.due_date)}.`,
        date: dateBR(dl.due_date),
        type: dl.status === 'completed' ? 'success' : dl.status === 'overdue' ? 'error' : 'warning',
        icon: Calendar,
      });
    });

    // Digital Certificates
    clientCertificates.forEach((cert: DigitalCertificate) => {
      const daysRemaining = Math.max(
        0,
        Math.ceil((new Date(cert.valid_until).getTime() - new Date().getTime()) / 86_400_000)
      );
      list.push({
        id: `cert-${cert.id}`,
        title: `Certificado: ${cert.label}`,
        description: `Tipo: ${cert.certificate_type.toUpperCase()} · Vence em ${dateBR(cert.valid_until)} (${daysRemaining} dias).`,
        date: dateBR(cert.valid_until),
        type: cert.status === 'expired' ? 'error' : cert.status === 'expiring' ? 'warning' : 'info',
        icon: Key,
      });
    });

    // Billing / Honorarios
    billingHistory.forEach((invoice: ClientBillingHistoryItem) => {
      list.push({
        id: `invoice-${invoice.id}`,
        title: `Honorário: ${invoice.description}`,
        description: `Mensalidade no valor de ${formatBRL(invoice.amount)} · Vencimento: ${dateBR(invoice.due_date)}`,
        date: dateBR(invoice.due_date),
        type: invoice.status === 'paid' ? 'success' : invoice.status === 'overdue' ? 'error' : 'warning',
        icon: DollarSign,
        action: invoice.status !== 'paid' && (
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs py-1 px-3 mt-1.5"
            onClick={async () => {
              try {
                await updateReceivableMutation.mutateAsync({
                  id: invoice.id,
                  payload: { status: 'paid', paid_at: new Date().toISOString().split('T')[0] },
                });
                toast.success('Honorário marcado como pago!');
              } catch {
                toast.error('Erro ao liquidar honorário.');
              }
            }}
          >
            Confirmar Pagamento Honorário
          </Button>
        ),
      });
    });

    return list.sort((a, b) => {
      const parseDate = (dStr: string) => {
        const parts = dStr.split('/');
        if (parts.length === 3) return new Date(`${parts[2]}-${parts[1]}-${parts[0]}`).getTime();
        return new Date(dStr).getTime();
      };
      return parseDate(b.date) - parseDate(a.date);
    });
  }, [billingHistory, clientCertificates, clientDeadlines, companyDocs, dasPayments, handlePayDas, updateReceivableMutation]);

  // Score Health calculation (client-specific)
  const healthScore = useMemo(() => {
    let score = 100;
    const overdueDas = dasPayments.filter((d) => d.status === 'overdue').length;
    const overdueDl = clientDeadlines.filter((d) => d.status === 'overdue').length;
    const expiredDocs = companyDocs.filter((d) => isExpired(d.expiration_date)).length;

    score -= overdueDas * 15;
    score -= overdueDl * 10;
    score -= expiredDocs * 10;

    return Math.max(0, Math.min(100, score));
  }, [dasPayments, clientDeadlines, companyDocs]);

  // Missing docs
  const missingDocsList = useMemo(() => {
    const required = ['cnpj', 'contrato_social', 'inscricao_municipal'];
    const uploaded = companyDocs.map((d) => d.document_type);
    const missing = required.filter((type) => !uploaded.includes(type));
    return missing.map((type) => docTypeLabel(type));
  }, [companyDocs]);

  // Pending DAS
  const dasPendingDetail = useMemo(() => {
    const pending = dasPayments.find((das) => das.status === 'pending' || das.status === 'overdue');
    if (pending) {
      return `Competência ${pending.period} no valor de ${formatBRL(pending.tax_amount)} (Vence em ${dateBR(pending.due_date)})`;
    }
    return 'Nenhuma guia DAS pendente.';
  }, [dasPayments]);

  // Pending certificate
  const certPendingDetail = useMemo(() => {
    const cert = clientCertificates.find((c) => c.status === 'expiring' || c.status === 'expired');
    if (cert) {
      return `Certificado ${cert.label} (Expira em ${dateBR(cert.valid_until)})`;
    }
    return 'Nenhum certificado digital expirando.';
  }, [clientCertificates]);

  const templates = useMemo(() => ({
    das: `Olá! Segue o lembrete de pagamento da guia DAS do Simples Nacional referente à {das_detalhe} para a empresa {cliente}.

Por favor, realize o pagamento e envie o comprovante.
Atenciosamente,
FiscWise`,

    documentos: `Olá! Identificamos que estão faltando alguns documentos oficiais da empresa {cliente} necessários para a regularidade operacional:

{documentos_pendentes}

Por favor, faça o upload direto no portal ou responda a esta mensagem com os arquivos em anexo.
Atenciosamente,
FiscWise`,

    certificado: `Olá! Gostaríamos de avisar que o seu certificado digital está expirando:
{certificado_detalhe} para a empresa {cliente}.

Para evitar interrupções no envio de obrigações e emissão de notas fiscais, solicitamos que providencie a renovação do mesmo o quanto antes.
Atenciosamente,
FiscWise`,

    personalizado: `Olá!
Gostaríamos de entrar em contato sobre a empresa {cliente}...

Atenciosamente,
FiscWise`,
  }), []);

  useEffect(() => {
    if (!client) {
      setComposedMessage('');
      return;
    }
    let msg = templates[selectedTemplate];
    msg = msg.replace(/{cliente}/g, client.name);
    msg = msg.replace(/{documentos_pendentes}/g, missingDocsList.length > 0 ? missingDocsList.map((d) => `- ${d}`).join('\n') : 'Nenhum documento pendente.');
    msg = msg.replace(/{das_detalhe}/g, dasPendingDetail);
    msg = msg.replace(/{certificado_detalhe}/g, certPendingDetail);
    setComposedMessage(msg);
  }, [selectedTemplate, client, missingDocsList, dasPendingDetail, certPendingDetail, templates]);

  const handleCopyWhatsApp = () => {
    if (!client) return;
    navigator.clipboard.writeText(composedMessage);
    toast.success('Mensagem copiada para a área de transferência!');
    
    const cleanedPhone = (client.phone || '').replace(/\D/g, '');
    const url = `https://api.whatsapp.com/send?phone=${cleanedPhone ? '55' + cleanedPhone : ''}&text=${encodeURIComponent(composedMessage)}`;
    window.open(url, '_blank');
  };

  const handleSendEmail = async () => {
    if (!client || sendReminder.isPending) return;
    if (!client.email) {
      toast.error('Cliente não possui e-mail cadastrado!');
      return;
    }
    const message = composedMessage.trim();
    if (!message) {
      toast.error('Escreva a mensagem antes de enviar.');
      return;
    }
    try {
      const result = await sendReminder.mutateAsync({ clientId: client.id, kind: 'custom', message });
      const t = describeClientEmailResult(result);
      toast[t.kind](t.message);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Erro ao enviar o e-mail.'));
    }
  };

  if (!client) {
    return (
      <div className="flex h-64 items-center justify-center">
        <p className="text-muted-foreground text-sm">Carregando dados da empresa...</p>
      </div>
    );
  }

  const tabs = [
    { id: 'resumo', label: 'Resumo', icon: User },
    { id: 'socios', label: 'Sócios', icon: Users },
    { id: 'documentos', label: 'Documentos', icon: FileText },
    { id: 'obrigacoes', label: 'Prazos', icon: ClipboardList },
    { id: 'guias', label: 'DAS & Guias', icon: Receipt },
    { id: 'certificados', label: 'Certificados', icon: Key },
    { id: 'monitor_fiscal', label: 'Monitor Fiscal', icon: Activity },
    { id: 'financeiro', label: 'Financeiro', icon: DollarSign },
    { id: 'comunicacao', label: 'Comunicação', icon: MessageSquare },
    { id: 'historico', label: 'Histórico', icon: Calendar },
    { id: 'notas', label: 'Notas', icon: Lock },
  ] as const;

  const view = buildClientAiSummaryView(clientAiSummary ?? null);

  return (
    <div className="flex flex-col h-full bg-background text-foreground">
      {/* Client Header Info */}
      <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 border-b border-border/80 px-4 py-4 sm:px-6 sm:py-5 bg-card shrink-0">
        <div className="flex items-center gap-3">
          <ProgressRing score={healthScore} size={48} strokeWidth={3} />
          <div>
            <h1 className="text-xl font-semibold text-foreground flex items-center gap-2">
              {client.name}
              <Badge variant={statusVariant[client.status]}>{statusLabel[client.status]}</Badge>
            </h1>
            <p className="text-xs text-muted-foreground font-mono">
              CNPJ/CPF: {client.document || 'Não informado'} · Código #{client.client_code}
            </p>
          </div>
        </div>
        {onClose && (
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setIsReportOpen(true)}
              className="gap-1.5 border-primary/30 text-primary hover:bg-primary/10"
            >
              <Printer className="h-4 w-4" />
              Gerar Relatório
            </Button>
            <Button variant="outline" size="sm" onClick={onClose}>
              Fechar
            </Button>
          </div>
        )}
      </div>

      {/* Abas: rolam na horizontal no celular e quebram em linhas a partir do tablet (nenhuma fica escondida). */}
      <div role="tablist" aria-label="Seções do cliente" className="flex border-b border-border bg-muted/10 px-4 sm:px-6 overflow-x-auto scrollbar md:flex-wrap md:overflow-visible shrink-0">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`-mb-px flex items-center gap-2 border-b-2 px-3 py-3 text-xs font-semibold whitespace-nowrap transition-colors ${
                activeTab === tab.id
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Tab Panels */}
      <div className="flex-1 overflow-y-auto p-6 scrollbar">
        {/* RESUMO */}
        {activeTab === 'resumo' && (
          <div className="space-y-6">
            {/* AI Summary Block */}
            <div className="rounded-lg border border-primary/20 bg-primary/5 p-5 space-y-4 shadow-sm">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4.5 w-4.5 text-primary" />
                  <h3 className="text-sm font-semibold text-foreground">
                    Resumo Operacional IA
                  </h3>
                </div>
                {view.documentsAnalyzedLabel && (
                  <span className="text-xs text-muted-foreground">{view.documentsAnalyzedLabel}</span>
                )}
              </div>
              <p className="text-sm text-foreground leading-relaxed">{view.summary}</p>
              <Button
                type="button"
                size="sm"
                variant={view.available ? 'outline' : 'default'}
                onClick={handleGenerateAiSummary}
                disabled={generateAiSummaryMutation.isPending || onlineOnly.disabled}
                title={onlineOnly.title}
                className="gap-1.5"
              >
                <Sparkles className="h-4 w-4" />
                {generateAiSummaryMutation.isPending
                  ? 'Gerando...'
                  : view.available
                  ? 'Atualizar resumo'
                  : 'Gerar resumo'}
              </Button>
            </div>

            {/* Profile Forms */}
            <form onSubmit={handleSubmitClient(onClientSubmit)} className="grid gap-6 md:grid-cols-2">
              <div className="space-y-4">
                <h3 className="text-xs font-semibold text-foreground border-b pb-1">
                  Ficha da Empresa
                </h3>
                <FormField label="Nome / Razão Social" htmlFor="name" error={clientErrors.name?.message} required>
                  <Input id="name" {...registerClient('name')} />
                </FormField>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="CNPJ / CPF" htmlFor="document" error={clientErrors.document?.message}>
                    <Input id="document" {...registerClient('document')} />
                  </FormField>
                  <FormField label="Tipo" htmlFor="entity_type" required>
                    <Select id="entity_type" {...registerClient('entity_type')}>
                      <option value="pj">Pessoa Jurídica</option>
                      <option value="pf">Pessoa Física</option>
                    </Select>
                  </FormField>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="Regime Fiscal" htmlFor="tax_regime">
                    <Select id="tax_regime" {...registerClient('tax_regime')}>
                      <option value="">Selecione</option>
                      <option value="Simples Nacional">Simples Nacional</option>
                      <option value="Lucro Presumido">Lucro Presumido</option>
                      <option value="Lucro Real">Lucro Real</option>
                      <option value="MEI">MEI</option>
                    </Select>
                  </FormField>
                  <FormField label="Status" htmlFor="status" required>
                    <Select id="status" {...registerClient('status')}>
                      <option value="active">Ativo</option>
                      <option value="onboarding">Em implantação</option>
                      <option value="inactive">Inativo</option>
                    </Select>
                  </FormField>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="E-mail" htmlFor="email" error={clientErrors.email?.message}>
                    <Input id="email" type="email" {...registerClient('email')} />
                  </FormField>
                  <FormField label="Telefone" htmlFor="phone">
                    <Input id="phone" {...registerClient('phone')} />
                  </FormField>
                </div>
              </div>

              {/* Responsible Person Form */}
              <div className="space-y-4">
                <h3 className="text-xs font-semibold text-foreground border-b pb-1">
                  Responsável Legal
                </h3>
                <FormField label="Nome do Responsável" htmlFor="responsible_name">
                  <Input id="responsible_name" {...registerClient('responsible_name')} />
                </FormField>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="CPF do Responsável" htmlFor="responsible_cpf">
                    <Input id="responsible_cpf" placeholder="000.000.000-00" {...registerClient('responsible_cpf')} />
                  </FormField>
                  <FormField label="Telefone do Responsável" htmlFor="responsible_phone">
                    <Input id="responsible_phone" {...registerClient('responsible_phone')} />
                  </FormField>
                </div>
                <FormField
                  label="E-mail do Responsável"
                  htmlFor="responsible_email"
                  error={clientErrors.responsible_email?.message}
                >
                  <Input id="responsible_email" type="email" {...registerClient('responsible_email')} />
                </FormField>
                <FormField label="Endereço Completo" htmlFor="responsible_address">
                  <Input id="responsible_address" {...registerClient('responsible_address')} />
                </FormField>
              </div>

              <div className="md:col-span-2 flex justify-end pt-4 border-t">
                <Button type="submit" disabled={isSavingClient} className="gap-2">
                  <Save className="h-4 w-4" />
                  {isSavingClient ? 'Salvando...' : 'Salvar Alterações'}
                </Button>
              </div>
            </form>
          </div>
        )}

        {/* SÓCIOS */}
        {activeTab === 'socios' && (
          <div className="space-y-6">
            <div className="flex items-center justify-between border-b pb-2">
              <h3 className="text-sm font-semibold text-foreground">
                Quadro de Sócios (QSA)
              </h3>
              {!showPartnerForm && (
                <Button
                  onClick={() => {
                    setPartnerToEdit(null);
                    setShowPartnerForm(true);
                  }}
                  size="sm"
                  className="gap-1.5"
                >
                  <Plus className="h-4 w-4" />
                  Adicionar Sócio
                </Button>
              )}
            </div>

            {showPartnerForm && (
              <form
                onSubmit={handleSubmitPartner(onPartnerSubmit)}
                className="bg-card text-card-foreground rounded-lg border border-primary/20 bg-card p-5 space-y-4"
              >
                <h4 className="text-xs font-semibold text-primary uppercase">
                  {partnerToEdit ? 'Editar Sócio' : 'Cadastrar Sócio'}
                </h4>
                <FormField label="Nome Completo" htmlFor="partner_name" error={partnerErrors.name?.message} required>
                  <Input id="partner_name" {...registerPartner('name')} />
                </FormField>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="CPF do Sócio" htmlFor="partner_cpf" error={partnerErrors.cpf?.message} required>
                    <Input id="partner_cpf" placeholder="000.000.000-00" {...registerPartner('cpf')} />
                  </FormField>
                  <FormField
                    label="Participação (%)"
                    htmlFor="participation_percentage"
                    error={partnerErrors.participation_percentage?.message}
                    required
                  >
                    <Input
                      id="participation_percentage"
                      type="number"
                      step="0.01"
                      {...registerPartner('participation_percentage', { valueAsNumber: true })}
                    />
                  </FormField>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <FormField label="Data de Entrada" htmlFor="entry_date">
                    <Input id="entry_date" type="date" {...registerPartner('entry_date')} />
                  </FormField>
                  <FormField label="Status" htmlFor="partner_status">
                    <Select id="partner_status" {...registerPartner('status')}>
                      <option value="active">Ativo</option>
                      <option value="inactive">Inativo</option>
                    </Select>
                  </FormField>
                </div>
                <FormField label="Notas adicionais" htmlFor="partner_notes">
                  <Input id="partner_notes" placeholder="Ex: Sócio Administrador" {...registerPartner('notes')} />
                </FormField>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setShowPartnerForm(false);
                      setPartnerToEdit(null);
                    }}
                  >
                    Cancelar
                  </Button>
                  <Button type="submit" disabled={isSavingPartner} size="sm" className="gap-1.5">
                    <CheckCircle className="h-4 w-4" />
                    Salvar Sócio
                  </Button>
                </div>
              </form>
            )}

            <div className="space-y-3">
              {partners.length === 0 ? (
                <div className="text-center py-10 border border-dashed rounded-lg text-muted-foreground">
                  Nenhum sócio vinculado a esta empresa.
                </div>
              ) : (
                partners.map((partner) => (
                  <div
                    key={partner.id}
                    className="bg-card text-card-foreground flex items-center justify-between p-4 rounded-lg border border-border/80"
                  >
                    <div>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="font-semibold text-foreground">{partner.name}</span>
                        <Badge variant={partner.status === 'active' ? 'success' : 'default'}>
                          {partner.status === 'active' ? 'Ativo' : 'Inativo'}
                        </Badge>
                        <span className="text-xs bg-primary/10 text-primary font-semibold px-1.5 py-0.5 rounded">
                          {partner.participation_percentage}%
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground font-mono">
                        CPF: {partner.cpf} {partner.entry_date ? `· Entrada: ${dateBR(partner.entry_date)}` : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => setPartnerToEdit(partner)} aria-label={`Editar sócio ${partner.name}`}>
                        <Edit2 className="h-4 w-4" aria-hidden="true" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-8 w-8 p-0 text-destructive hover:bg-destructive/10"
                        onClick={() => handleDeletePartner(partner.id, partner.name)}
                        aria-label={`Excluir sócio ${partner.name}`}
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* DOCUMENTOS */}
        {activeTab === 'documentos' && (
          <div className="space-y-6">
            {/* Alert on Expired Docs */}
            {companyDocs.some((d) => isExpired(d.expiration_date)) && (
              <div className="rounded-lg border border-destructive/20 bg-destructive/5 p-4 flex gap-3 items-start">
                <AlertTriangle className="h-5 w-5 text-destructive shrink-0 mt-0.5" />
                <div>
                  <h4 className="text-sm font-semibold text-destructive">Documentos Vencidos</h4>
                  <p className="text-xs text-destructive/80 mt-0.5">
                    Providencie a renovação de alvarás ou certidões expiradas.
                  </p>
                </div>
              </div>
            )}

            {/* AI Document Parser List */}
            <div className="space-y-3">
              <h3 className="text-xs font-semibold text-foreground border-b pb-1">
                Documentos Analisados por IA
              </h3>
              {isLoadingParsedDocs ? (
                <div className="py-4 text-center text-xs text-muted-foreground">Carregando documentos com IA...</div>
              ) : parsedClientDocs.length === 0 ? (
                <div className="text-center py-6 border border-dashed rounded-lg text-xs text-muted-foreground">
                  Nenhum documento processado por IA.
                </div>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  {parsedClientDocs.map((doc) => {
                    const aiView = buildDocumentAiView(doc);
                    return (
                      <div key={doc.id} className="bg-card text-card-foreground rounded-lg border p-4 space-y-3">
                        <div className="flex justify-between items-start">
                          <div>
                            <h4 className="font-semibold text-sm text-foreground truncate max-w-[200px]" title={doc.name}>
                              {doc.name}
                            </h4>
                            <p className="text-xs text-muted-foreground uppercase">{doc.document_type}</p>
                          </div>
                          <Badge variant={aiView.parseStatusVariant}>{aiView.parseStatusLabel}</Badge>
                        </div>
                        {aiView.classification && (
                          <div className="text-xs text-muted-foreground space-y-1">
                            <p className="flex items-center gap-1 font-semibold text-primary">
                              <Sparkles className="w-3.5 h-3.5" /> {aiView.classification.documentType}
                            </p>
                            {aiView.classification.fields.map((f) => (
                              <p key={f.label}>
                                <strong>{f.label}:</strong> {f.value}
                              </p>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Upload Document */}
            <div className="bg-card text-card-foreground border rounded-lg p-5 space-y-4">
              <h3 className="text-xs font-semibold text-foreground">
                Upload de Documento Oficial
              </h3>
              <div className="grid grid-cols-2 gap-4">
                <FormField label="Tipo de Documento" htmlFor="document_type">
                  <Select id="document_type" value={selectedDocType} onChange={(e) => setSelectedDocType(e.target.value)}>
                    {DOCUMENT_TYPES.map((type) => (
                      <option key={type.value} value={type.value}>
                        {type.label}
                      </option>
                    ))}
                  </Select>
                </FormField>
                <FormField label="Data de Vencimento" htmlFor="doc_expiration">
                  <Input id="doc_expiration" type="date" value={docExpiration} onChange={(e) => setDocExpiration(e.target.value)} />
                </FormField>
              </div>
              <FormField label="Anotações" htmlFor="doc_notes">
                <Input id="doc_notes" placeholder="Ex: Exercício 2026" value={docNotes} onChange={(e) => setDocNotes(e.target.value)} />
              </FormField>
              <div className="flex justify-end">
                <label className={onlineOnly.disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer'} title={onlineOnly.title}>
                  <input type="file" className="sr-only" onChange={handleDocUpload} disabled={uploadingFile || onlineOnly.disabled} />
                  <span className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground shadow hover:bg-primary/95 transition-colors">
                    <Upload className="h-4 w-4" />
                    {uploadingFile ? 'Enviando...' : 'Selecionar & Upload'}
                  </span>
                </label>
              </div>
            </div>

            {/* Uploaded List */}
            <div className="space-y-3">
              <h3 className="text-xs font-semibold text-foreground border-b pb-1">
                Documentos Arquivados
              </h3>
              {companyDocs.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground text-sm">Nenhum documento oficial.</div>
              ) : (
                companyDocs.map((doc) => (
                  <div key={doc.id} className="bg-card text-card-foreground flex items-center justify-between p-4 rounded-lg border border-border/80">
                    <div>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="font-semibold text-foreground">{docTypeLabel(doc.document_type)}</span>
                        <Badge variant={isExpired(doc.expiration_date) ? 'error' : isExpiringSoon(doc.expiration_date) ? 'warning' : 'success'}>
                          {isExpired(doc.expiration_date) ? 'Expirado' : isExpiringSoon(doc.expiration_date) ? 'Expira em breve' : 'Válido'}
                        </Badge>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Enviado em {new Date(doc.upload_date).toLocaleDateString('pt-BR')} 
                        {doc.expiration_date ? ` · Vencimento: ${dateBR(doc.expiration_date)}` : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <a href={doc.file_url} target="_blank" rel="noopener noreferrer" className={buttonVariants({ variant: 'ghost', size: 'sm', className: 'h-8 w-8 p-0' })} title="Baixar" aria-label={`Baixar ${doc.document_type}`}>
                          <FileDown className="h-4.5 w-4.5" aria-hidden="true" />
                        </a>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-8 w-8 p-0 text-destructive hover:bg-destructive/10"
                        onClick={() => handleDeleteDoc(doc.id, doc.document_type)}
                        title="Excluir"
                        aria-label={`Excluir documento ${doc.document_type}`}
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* OBRIGAÇÕES / PRAZOS */}
        {activeTab === 'obrigacoes' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Agenda de Compromissos Fiscais
            </h3>
            {(() => {
              const overdueCount = clientDeadlines.filter((d) => d.status === 'overdue').length;
              if (overdueCount === 0) return null;
              return (
                <div className="rounded-lg border border-destructive/20 bg-destructive/5 p-4 flex gap-3 items-center justify-between">
                  <div className="flex gap-2.5 items-center">
                    <AlertTriangle className="h-5 w-5 text-destructive shrink-0" />
                    <span className="text-xs text-destructive font-semibold">
                      Atenção: Este cliente possui {overdueCount} obrigação(ões) em atraso!
                    </span>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs py-1 border-destructive/30 text-destructive bg-destructive/10 hover:bg-destructive/15"
                    onClick={() => {
                      setSelectedTemplate('das');
                      setActiveTab('comunicacao');
                    }}
                  >
                    Cobrar Cliente
                  </Button>
                </div>
              );
            })()}
            {clientDeadlines.length === 0 ? (
              <div className="text-center py-10 border border-dashed rounded-lg text-muted-foreground text-sm">
                Nenhum prazo cadastrado para este cliente.
              </div>
            ) : (
              <div className="space-y-3">
                {clientDeadlines.map((dl) => (
                  <div key={dl.id} className="bg-card text-card-foreground flex items-center justify-between p-4 rounded-lg border border-border/80">
                    <div>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="font-semibold text-foreground">{dl.title}</span>
                        <SyncRowMarker status={dl._sync_status} error={dl._sync_error} />
                        <Badge variant={dl.status === 'completed' ? 'success' : dl.status === 'overdue' ? 'error' : dl.status === 'cancelled' ? 'default' : 'warning'}>
                          {dl.status === 'completed' ? 'Concluído' : dl.status === 'overdue' ? 'Atrasado' : dl.status === 'cancelled' ? 'Cancelado' : 'Pendente'}
                        </Badge>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Categoria: {dl.category} · Vencimento: {dateBR(dl.due_date)}
                      </p>
                    </div>
                    {dl.status !== 'completed' && (
                      <Button variant="ghost" size="sm" className="h-8 w-8 p-0 text-destructive hover:bg-destructive/10" onClick={() => handleDeleteDeadline(dl.id)} title="Excluir prazo" aria-label="Excluir prazo">
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* GUIAS & DAS */}
        {activeTab === 'guias' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Guia DAS & Receitas
            </h3>
            {dasPayments.length === 0 ? (
              <div className="text-center py-10 border border-dashed rounded-lg text-muted-foreground text-sm">
                Nenhuma guia DAS gerada para este cliente.
              </div>
            ) : (
              <div className="space-y-3">
                {dasPayments.map((das) => (
                  <div key={das.id} className="bg-card text-card-foreground flex items-center justify-between p-4 rounded-lg border border-border/80">
                    <div>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="font-semibold text-foreground">Competência {das.period}</span>
                        <Badge variant={das.status === 'paid' ? 'success' : das.status === 'overdue' ? 'error' : 'warning'}>
                          {das.status === 'paid' ? 'Pago' : das.status === 'overdue' ? 'Atrasado' : 'Pendente'}
                        </Badge>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Faturamento: {formatBRL(das.revenue)} · Imposto: {formatBRL(das.tax_amount)} · Vencimento: {dateBR(das.due_date)}
                      </p>
                    </div>
                    {das.status !== 'paid' && (
                      <Button variant="outline" size="sm" onClick={() => handlePayDas(das.id)}>
                        Marcar como Pago
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* CERTIFICADOS */}
        {activeTab === 'certificados' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Certificados Digitais
            </h3>
            {(() => {
              const hasExpiring = clientCertificates.some((c) => c.status === 'expiring' || c.status === 'expired');
              if (!hasExpiring) return null;
              return (
                <div className="rounded-lg border border-warning/20 bg-warning/5 p-4 flex gap-3 items-center justify-between">
                  <div className="flex gap-2.5 items-center">
                    <AlertTriangle className="h-5 w-5 text-warning shrink-0" />
                    <span className="text-xs text-warning font-semibold">
                      Alerta: Certificado digital expirando ou vencido detectado!
                    </span>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs py-1 border-warning/30 text-warning bg-warning/10 hover:bg-warning/15"
                    onClick={() => {
                      setSelectedTemplate('certificado');
                      setActiveTab('comunicacao');
                    }}
                  >
                    Avisar Cliente
                  </Button>
                </div>
              );
            })()}
            {clientCertificates.length === 0 ? (
              <div className="text-center py-10 border border-dashed rounded-lg text-muted-foreground text-sm">
                Nenhum certificado cadastrado para este cliente.
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                {clientCertificates.map((cert) => {
                  const daysRemaining = Math.max(
                    0,
                    Math.ceil((new Date(cert.valid_until).getTime() - new Date().getTime()) / 86_400_000)
                  );
                  const isCritical = daysRemaining <= 15;
                  const isWarning = daysRemaining <= 30 && daysRemaining > 15;

                  return (
                    <Card key={cert.id} className="p-4 space-y-3">
                      <div>
                        <span className="text-xs uppercase font-semibold text-primary">TIPO {cert.certificate_type.toUpperCase()}</span>
                        <h4 className="font-semibold text-foreground truncate">
                          {cert.label}
                          <SyncRowMarker status={cert._sync_status} error={cert._sync_error} className="ml-1.5" />
                        </h4>
                      </div>
                      <div>
                        <div className="flex justify-between items-center text-xs mb-1">
                          <span className="text-muted-foreground">Validade: {dateBR(cert.valid_until)}</span>
                          <span className={cn('font-semibold', isCritical ? 'text-destructive' : isWarning ? 'text-warning' : 'text-success')}>
                            {daysRemaining} dias
                          </span>
                        </div>
                        <div className="h-1.5 bg-muted rounded-full overflow-hidden">
                          <div
                            className={cn('h-full', isCritical ? 'bg-destructive' : isWarning ? 'bg-warning' : 'bg-success')}
                            style={{ width: `${Math.min(100, (daysRemaining / 365) * 100)}%` }}
                          />
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* FINANCEIRO */}
        {activeTab === 'financeiro' && (
          <div className="space-y-6">
            <div className="flex items-center justify-between border-b pb-2">
              <h3 className="text-sm font-semibold text-foreground">
                Configuração de Honorários
              </h3>
              {!editBilling ? (
                <Button size="sm" onClick={() => setEditBilling(true)}>Editar Honorário</Button>
              ) : (
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => setEditBilling(false)}>Cancelar</Button>
                  <Button size="sm" onClick={handleSaveBilling}>Salvar</Button>
                </div>
              )}
            </div>

            {billingConfig && (
              <div className="grid gap-4 md:grid-cols-2">
                <Card className="p-4">
                  <div className="text-xs text-muted-foreground uppercase font-semibold mb-1">Valor Mensal</div>
                  {!editBilling ? (
                    <p className="text-2xl font-semibold text-foreground">{formatBRL(billingConfig.monthly_fee)}</p>
                  ) : (
                    <Input aria-label="Valor mensal" type="text" value={billingFee} onChange={(e) => setBillingFee(maskBRLInput(e.target.value))} />
                  )}
                </Card>
                <Card className="p-4">
                  <div className="text-xs text-muted-foreground uppercase font-semibold mb-1">Dia de Cobrança</div>
                  {!editBilling ? (
                    <p className="text-2xl font-semibold text-foreground">{billingConfig.billing_day ? `Dia ${billingConfig.billing_day}` : "Não definido"}</p>
                  ) : (
                    <Select aria-label="Dia de cobrança" value={billingDay} onChange={(e) => setBillingDay(Number(e.target.value))}>
                      {Array.from({ length: 28 }).map((_, i) => (
                        <option key={i + 1} value={i + 1}>Dia {i + 1}</option>
                      ))}
                    </Select>
                  )}
                </Card>
              </div>
            )}

            <div className="space-y-3">
              <h3 className="text-xs font-semibold text-foreground border-b pb-1">
                Histórico de Recebimentos
              </h3>
              {billingHistory.length === 0 ? (
                <div className="text-center py-6 text-xs text-muted-foreground">Nenhuma fatura emitida.</div>
              ) : (
                <div className="space-y-2">
                  {billingHistory.map((invoice) => (
                    <div key={invoice.id} className="bg-card text-card-foreground flex items-center justify-between p-3 rounded-lg border border-border/80 text-xs">
                      <div>
                        <p className="font-semibold text-foreground">{invoice.description}</p>
                        <p className="text-muted-foreground">Vencimento: {dateBR(invoice.due_date)}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-foreground">{formatBRL(invoice.amount)}</span>
                        <Badge variant={invoice.status === 'paid' ? 'success' : invoice.status === 'overdue' ? 'error' : 'warning'}>
                          {invoice.status.toUpperCase()}
                        </Badge>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* COMUNICAÇÃO */}
        {activeTab === 'comunicacao' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Comunicação com o Cliente
            </h3>

            <div className="grid gap-6 md:grid-cols-[1.2fr_0.8fr]">
              <div className="space-y-4">
                <FormField label="Selecione um Modelo de Mensagem" htmlFor="message_template">
                  <Select
                    id="message_template"
                    value={selectedTemplate}
                    onChange={(e) => setSelectedTemplate(e.target.value as MessageTemplate)}
                  >
                    <option value="das">Lembrete de Guia DAS</option>
                    <option value="documentos">Cobrança de Documentos Pendentes</option>
                    <option value="certificado">Aviso de Certificado Expirando</option>
                    <option value="personalizado">Mensagem Personalizada</option>
                  </Select>
                </FormField>

                <FormField label="Mensagem Formatada" htmlFor="message_composer">
                  <textarea
                    id="message_composer"
                    rows={10}
                    value={composedMessage}
                    onChange={(e) => setComposedMessage(e.target.value)}
                    className="w-full rounded-lg border border-border bg-background p-4 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring focus:border-transparent scrollbar"
                  />
                </FormField>

                <div className="flex flex-wrap gap-2">
                  <Button onClick={handleCopyWhatsApp} className="gap-1.5 bg-success text-background hover:bg-success/90">
                    Copiar WhatsApp
                  </Button>
                  <Button onClick={handleSendEmail} disabled={sendingEmail} className="gap-1.5">
                    {sendingEmail ? 'Enviando...' : 'Enviar por E-mail'}
                  </Button>
                </div>
              </div>

              {/* Live WhatsApp chat widget */}
              <div className="space-y-4">
                {/* WhatsApp oficial ainda em homologação (D-04): sem o widget, sem chamar a API. */}
                {isFeatureEnabled('feature_whatsapp') && (
                  <ClientWhatsAppWidget clientId={client.id} clientPhone={client.phone || null} />
                )}
                
                {/* Dynamically resolved variables card */}
                <Card className="p-4 space-y-2 text-xs leading-relaxed text-muted-foreground border border-border bg-card">
                  <h4 className="font-semibold text-foreground text-xs">Variáveis Dinâmicas Resolvidas</h4>
                  <ul className="list-disc pl-4 space-y-1 font-mono text-xs text-muted-foreground">
                    <li>{`{cliente}`} = {client.name}</li>
                    <li>{`{documentos_pendentes}`} = {missingDocsList.join(', ') || 'Nenhum pendente'}</li>
                    <li>{`{das_detalhe}`} = {dasPendingDetail}</li>
                    <li>{`{certificado_detalhe}`} = {certPendingDetail}</li>
                  </ul>
                </Card>
              </div>
            </div>

            {/* Acesso ao portal do cliente (link mágico, sem senha) */}
            <div className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h4 className="text-sm font-semibold text-foreground">Portal do cliente</h4>
                <p className="text-xs text-muted-foreground">
                  Envie um link de uso único para o cliente entrar no portal e acompanhar guias,
                  documentos e pendências.
                </p>
              </div>
              <PortalAccessButton clientId={client.id} clientName={client.name} clientEmail={client.email} />
            </div>
          </div>
        )}

        {/* HISTÓRICO / TIMELINE */}
        {activeTab === 'historico' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Timeline de Atividades
            </h3>
            <FiscalTimeline items={timelineItems} />
          </div>
        )}

        {/* MONITOR FISCAL */}
        {activeTab === 'monitor_fiscal' && (
          <div className="space-y-6">
            {/* Header com Ações e Sincronização */}
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-border pb-4">
              <div>
                <h3 className="text-sm font-semibold text-foreground">
                  Monitor Fiscal
                </h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {monitorSummary?.last_sync_at
                    ? `Última consulta cadastral em: ${new Date(
                        monitorSummary.last_sync_at
                      ).toLocaleString('pt-BR')}`
                    : 'A situação cadastral deste CNPJ ainda não foi consultada.'}
                </p>
              </div>
              <Button
                size="sm"
                variant="default"
                disabled={syncMonitorMutation.isPending || onlineOnly.disabled}
                title={onlineOnly.disabled ? OFFLINE_SERVER_NOTICE : undefined}
                onClick={async () => {
                  try {
                    const res = await syncMonitorMutation.mutateAsync();
                    if (res.status === 'error') {
                      toast.error(res.message);
                    } else {
                      toast.success('Situação cadastral atualizada.');
                    }
                    refetchDocs();
                  } catch (err) {
                    toast.error(getApiErrorMessage(err, 'Erro ao consultar a situação cadastral.'));
                  }
                }}
                className="gap-2 shrink-0 bg-primary hover:bg-primary/95 text-primary-foreground font-semibold shadow-sm"
              >
                <RefreshCw
                  className={cn(
                    'h-4 w-4',
                    syncMonitorMutation.isPending && 'animate-spin'
                  )}
                />
                {syncMonitorMutation.isPending ? 'Consultando...' : 'Consultar situação cadastral'}
              </Button>
            </div>

            {/* Situação cadastral real (BrasilAPI) */}
            {(() => {
              const details = monitorSummary?.situation_details ?? null;
              const badge = registryBadge(monitorSummary?.cnpj_status);
              const situationDate = formatRegistryDate(details?.data_situacao_cadastral);
              const openedAt = formatRegistryDate(details?.data_inicio_atividade);
              return (
                <Card className="p-5 space-y-4 border border-border/80 bg-card relative overflow-hidden">
                  <div className="flex justify-between items-start gap-3">
                    <div>
                      <h4 className="text-xs font-semibold text-muted-foreground">
                        Situação cadastral do CNPJ
                      </h4>
                      <p className="text-sm font-semibold text-foreground mt-1">
                        {details?.razao_social || client.name}
                      </p>
                      <p className="text-xs font-mono text-muted-foreground mt-0.5">
                        CNPJ: {client.document || 'Não informado'}
                      </p>
                    </div>
                    <div className="text-right shrink-0">
                      <Badge variant={badge.tone}>{badge.label}</Badge>
                      {situationDate && (
                        <p className="text-xs text-muted-foreground mt-1">desde {situationDate}</p>
                      )}
                    </div>
                  </div>

                  {details?.status === 'error' && (
                    <p className="text-xs text-warning">
                      Última consulta falhou: {details.last_error}. Os dados abaixo são da consulta anterior, se houver.
                    </p>
                  )}

                  {monitorSummary?.registry_source ? (
                    <div className="border-t border-border/60 pt-3 grid gap-3 text-xs sm:grid-cols-2">
                      <div>
                        <span className="text-muted-foreground">Atividade principal (CNAE):</span>
                        <p className="font-medium text-foreground">
                          {details?.cnae_fiscal
                            ? `${details.cnae_fiscal} — ${details.cnae_fiscal_descricao || ''}`
                            : 'Não informada'}
                        </p>
                      </div>
                      <div>
                        <span className="text-muted-foreground">Natureza jurídica:</span>
                        <p className="font-medium text-foreground">
                          {details?.natureza_juridica || 'Não informada'}
                        </p>
                      </div>
                      <div>
                        <span className="text-muted-foreground">Optante pelo Simples / MEI:</span>
                        <p className="font-medium text-foreground">
                          Simples: {formatOption(details?.opcao_pelo_simples)} · MEI:{' '}
                          {formatOption(details?.opcao_pelo_mei)}
                        </p>
                      </div>
                      <div>
                        <span className="text-muted-foreground">Início de atividade:</span>
                        <p className="font-medium text-foreground">{openedAt || 'Não informado'}</p>
                      </div>
                      <p className="text-xs text-muted-foreground sm:col-span-2">
                        Fonte: {monitorSummary.registry_source === 'brasilapi' ? 'BrasilAPI (dados públicos da Receita Federal)' : 'simulação de teste'}
                      </p>
                    </div>
                  ) : (
                    <p className="border-t border-border/60 pt-3 text-xs text-muted-foreground">
                      Clique em “Consultar situação cadastral” para buscar os dados públicos do CNPJ.
                    </p>
                  )}
                </Card>
              );
            })()}

            {/* Débitos, CND e NF-e: dependem do SERPRO (não contratado) */}
            <EmptyState
              icon={Lock}
              title="Débitos, CND e NF-e indisponíveis"
              description={
                monitorSummary?.message ||
                'Consulta de débitos/CND/NF-e exige integração com a Receita (SERPRO) — não configurada'
              }
              className="max-w-none"
            />
          </div>
        )}

        {/* NOTAS INTERNAS */}
        {activeTab === 'notas' && (
          <div className="space-y-6">
            <h3 className="text-sm font-semibold text-foreground border-b pb-2">
              Anotações Internas Privadas
            </h3>
            <div className="space-y-4">
              <FormField label="Anotações Operacionais" htmlFor="client_notes_textarea">
                <textarea
                  id="client_notes_textarea"
                  rows={8}
                  defaultValue={client.notes || ''}
                  placeholder="Digite anotações operacionais, preferências do cliente ou rotinas particulares..."
                  className="w-full rounded-lg border border-border bg-background p-4 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring focus:border-transparent scrollbar"
                />
              </FormField>
              <div className="flex justify-end">
                <Button
                  onClick={async () => {
                    const txt = (document.getElementById('client_notes_textarea') as HTMLTextAreaElement)?.value || '';
                    try {
                      await updateClientMutation.mutateAsync({
                        id: clientId,
                        payload: { notes: txt },
                      });
                      toast.success('Notas salvas com sucesso');
                    } catch {
                      toast.error('Erro ao salvar notas.');
                    }
                  }}
                  className="gap-1.5"
                >
                  <Save className="w-4 h-4" /> Salvar Notas
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>

      <ClientStatusReportModal
        isOpen={isReportOpen}
        onClose={() => setIsReportOpen(false)}
        client={client}
        partners={partners}
        deadlines={clientDeadlines}
        companyDocs={companyDocs}
        certificates={clientCertificates}
        billingHistory={billingHistory}
        healthScore={healthScore}
      />
      {confirmDialog}
    </div>
  );
}
