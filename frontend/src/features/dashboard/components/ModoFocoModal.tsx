import { useState, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  CheckCircle,
  Calendar,
  Key,
  DollarSign,
  ChevronRight,
  Clock,
  Send,
  User,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  useDeadlines,
  useCertificates,
  useReceivables,
  useClients,
  useUpdateDeadline,
  useUpdateReceivable,
  dateBR,
  type AccountReceivable,
  type DeadlineItem,
  type DigitalCertificate,
} from '@/lib/hooks/useOperations';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/ui/Dialog';
import { formatBRL } from '@/lib/format';
import { getApiErrorMessage } from '@/lib/api';
import {
  describeClientEmailResult,
  useSendClientReminder,
  type ClientReminderKind,
} from '@/lib/hooks/useNotifications';
import { focusQueueState } from './focusQueue';
import { addLocalDays, parseLocalDate, toLocalISODate } from '@/lib/dates';
import { transitions } from '@/lib/motion';

interface ModoFocoModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface FocusTask {
  id: string;
  type: 'deadline' | 'certificate' | 'receivable';
  title: string;
  clientName: string;
  dueDate: string;
  description: string;
  originalItem: DeadlineItem | DigitalCertificate | AccountReceivable;
}

/**
 * Modo Foco (D-11): uma pendência por vez, com ação real em cada uma.
 * Sem pontuação: o resumo final mostra só o que foi feito (PAI-02).
 */
export function ModoFocoModal({ isOpen, onClose }: ModoFocoModalProps) {
  const { data: clients = [] } = useClients();
  const { data: deadlines = [] } = useDeadlines();
  const { data: certificates = [] } = useCertificates();
  const { data: receivables = [] } = useReceivables();

  const updateDeadlineMutation = useUpdateDeadline();
  const updateReceivableMutation = useUpdateReceivable();

  const sendReminder = useSendClientReminder();

  // Ids das tarefas já tratadas (resolvidas, adiadas, puladas): ver focusQueue.ts.
  const [handledIds, setHandledIds] = useState<ReadonlySet<string>>(() => new Set());
  const [direction, setDirection] = useState(0); // -1 for left, 1 for right
  const [resolvedCount, setResolvedCount] = useState(0);
  const [snoozedCount, setSnoozedCount] = useState(0);
  const [skippedCount, setSkippedCount] = useState(0);

  // Clients mapping for fast lookup
  const clientMap = useMemo(() => {
    return new Map(clients.map((c) => [c.id, c.name]));
  }, [clients]);

  // Compile pending tasks
  const focusTasks = useMemo(() => {
    const list: FocusTask[] = [];

    // 1. Pending or overdue deadlines due today or in the past
    const todayStr = new Date().toISOString().split('T')[0];
    deadlines.forEach((dl) => {
      if (dl.status === 'pending' || dl.status === 'overdue') {
        const isPastOrToday = dl.due_date <= todayStr;
        if (isPastOrToday) {
          list.push({
            id: `deadline-${dl.id}`,
            type: 'deadline',
            title: dl.title,
            clientName: clientMap.get(dl.client_id) || 'Cliente não identificado',
            dueDate: dl.due_date,
            description: dl.description || `${dl.category} - Compromisso operacional.`,
            originalItem: dl,
          });
        }
      }
    });

    // 2. Certificates expiring in next 30 days
    const next30Days = new Date();
    next30Days.setDate(next30Days.getDate() + 30);
    const next30DaysStr = next30Days.toISOString().split('T')[0];
    
    certificates.forEach((cert) => {
      if (cert.status === 'expiring' || (cert.valid_until <= next30DaysStr && cert.status !== 'expired' && cert.status !== 'revoked')) {
        list.push({
          id: `certificate-${cert.id}`,
          type: 'certificate',
          title: `Renovar certificado: ${cert.label}`,
          clientName: clientMap.get(cert.client_id) || 'Cliente não identificado',
          dueDate: cert.valid_until,
          description: `Certificado do tipo ${cert.certificate_type.toUpperCase()} está próximo do vencimento.`,
          originalItem: cert,
        });
      }
    });

    // 3. Overdue accounts receivables
    receivables.forEach((rec) => {
      if (rec.status === 'overdue') {
        list.push({
          id: `receivable-${rec.id}`,
          type: 'receivable',
          title: `Cobrança: ${rec.description}`,
          clientName: clientMap.get(rec.client_id) || 'Cliente não identificado',
          dueDate: rec.due_date,
          description: `Honorário em atraso no valor de ${formatBRL(rec.amount)}.`,
          originalItem: rec,
        });
      }
    });

    return list;
  }, [deadlines, certificates, receivables, clientMap]);

  const queue = focusQueueState(focusTasks, handledIds);
  const currentTask = queue.current;
  const totalTasks = queue.total;
  const isCompleted = queue.finished;
  const busy =
    sendReminder.isPending || updateDeadlineMutation.isPending || updateReceivableMutation.isPending;

  const markHandled = (taskId: string) => {
    setDirection(1);
    setHandledIds((prev) => new Set(prev).add(taskId));
  };

  /** Envia o lembrete por e-mail; devolve true só se o provedor aceitou. */
  const remindClient = async (task: FocusTask): Promise<boolean> => {
    const clientId = (task.originalItem as { client_id: string }).client_id;
    let kind: ClientReminderKind = 'custom';
    let message: string | undefined;
    if (task.type === 'receivable') {
      kind = 'payment';
    } else if (task.type === 'certificate') {
      const cert = task.originalItem as DigitalCertificate;
      message =
        `Olá ${task.clientName},\n\n` +
        `O certificado digital "${cert.label}" vence em ${dateBR(cert.valid_until)}. ` +
        'Sem ele não conseguimos emitir notas nem acessar os sistemas da Receita em seu nome.\n\n' +
        'Por favor, providencie a renovação e nos envie o novo certificado.\n\n' +
        'Atenciosamente,\nSeu escritório contábil';
    } else {
      kind = 'pending_documents';
    }
    try {
      const result = await sendReminder.mutateAsync({ clientId, kind, message });
      const t = describeClientEmailResult(result);
      toast[t.kind](t.message);
      return result.sent;
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Erro ao enviar o lembrete.'));
      return false;
    }
  };

  const handleResolve = async () => {
    if (!currentTask || busy) return;
    const task = currentTask;

    try {
      if (task.type === 'deadline') {
        await updateDeadlineMutation.mutateAsync({
          id: task.originalItem.id,
          payload: { status: 'completed' },
        });
        toast.success('Tarefa marcada como concluída!');
      } else if (task.type === 'receivable') {
        await updateReceivableMutation.mutateAsync({
          id: task.originalItem.id,
          payload: { status: 'paid', paid_at: new Date().toISOString().split('T')[0] },
        });
        toast.success('Honorário marcado como pago!');
      } else if (task.type === 'certificate') {
        // Só conta como resolvida se o e-mail saiu de verdade.
        if (!(await remindClient(task))) return;
      }
      setResolvedCount((prev) => prev + 1);
      markHandled(task.id);
    } catch {
      toast.error('Erro ao resolver tarefa.');
    }
  };

  const handleSnooze = async () => {
    if (!currentTask || busy || currentTask.type === 'certificate') return;
    const task = currentTask;

    try {
      // Postpone by 7 days
      const currentDueDate = parseLocalDate(currentTask.dueDate) ?? new Date();
      const newDueDateStr = toLocalISODate(addLocalDays(currentDueDate, 7));

      if (task.type === 'deadline') {
        await updateDeadlineMutation.mutateAsync({
          id: task.originalItem.id,
          payload: { due_date: newDueDateStr },
        });
        toast.success(`Tarefa adiada para ${dateBR(newDueDateStr)}`);
      } else if (task.type === 'receivable') {
        await updateReceivableMutation.mutateAsync({
          id: task.originalItem.id,
          payload: { due_date: newDueDateStr },
        });
        toast.success(`Cobrança adiada para ${dateBR(newDueDateStr)}`);
      }
      setSnoozedCount((prev) => prev + 1);
      markHandled(task.id);
    } catch {
      toast.error('Erro ao adiar tarefa.');
    }
  };

  const handleWaitingClient = async () => {
    if (!currentTask || busy) return;
    const task = currentTask;

    try {
      if (task.type === 'deadline') {
        await updateDeadlineMutation.mutateAsync({
          id: task.originalItem.id,
          payload: { description: `[Aguardando Cliente] ${task.description}` },
        });
        toast.success('Marcado como aguardando cliente');
      } else if (!(await remindClient(task))) {
        // Lembrete não saiu: a tarefa continua na fila.
        return;
      }
      setResolvedCount((prev) => prev + 1); // treat as addressed
      markHandled(task.id);
    } catch {
      toast.error('Erro ao atualizar status.');
    }
  };

  const handleSkip = () => {
    if (!currentTask) return;
    setSkippedCount((prev) => prev + 1);
    markHandled(currentTask.id);
  };

  const taskTypeConfig = {
    deadline: {
      label: 'Obrigação fiscal',
      icon: Calendar,
      color: 'text-warning bg-warning/10 border-warning/30',
      actionLabel: 'Concluir obrigação',
    },
    certificate: {
      label: 'Certificado digital',
      icon: Key,
      color: 'text-primary bg-primary/10 border-primary/30',
      actionLabel: 'Avisar cliente',
    },
    receivable: {
      label: 'Honorário em atraso',
      icon: DollarSign,
      color: 'text-success bg-success/10 border-success/30',
      actionLabel: 'Confirmar pagamento',
    },
  };

  const slideVariants = {
    enter: (dir: number) => ({
      x: dir > 0 ? 300 : -300,
      opacity: 0,
    }),
    center: {
      x: 0,
      opacity: 1,
    },
    exit: (dir: number) => ({
      x: dir < 0 ? 300 : -300,
      opacity: 0,
    }),
  };

  return (
    <Dialog open={isOpen} onClose={onClose} title="Modo Foco" className="max-w-2xl">
        {/* Progresso */}
        {totalTasks > 0 && !isCompleted && (
          <div
            className="-mx-5 -mt-4 mb-4 h-1 bg-muted"
            role="progressbar"
            aria-label="Progresso do Modo Foco"
            aria-valuemin={0}
            aria-valuemax={totalTasks}
            aria-valuenow={queue.position}
          >
            <div
              className="h-full w-full origin-left bg-primary transition-transform duration-base ease-standard"
              style={{ transform: `scaleX(${queue.position / totalTasks})` }}
            />
          </div>
        )}

        <div className="py-2">
          {totalTasks === 0 ? (
            <div className="text-center py-10 space-y-4">
              <CheckCircle className="h-16 w-16 text-success mx-auto" />
              <h3 className="text-xl font-semibold text-foreground">Nenhuma pendência para hoje</h3>
              <p className="text-sm text-muted-foreground max-w-md mx-auto">
                Não há obrigações vencidas ou vencendo hoje, certificados vencendo em 30 dias nem honorários em atraso.
              </p>
              <Button onClick={onClose} className="mt-4">
                Voltar ao painel
              </Button>
            </div>
          ) : isCompleted || !currentTask ? (
            /* SUCCESS COMPLETION SCREEN */
            <div className="text-center py-6 space-y-6">
              <div className="relative inline-block">
                <div className="relative border border-primary/30 bg-primary/10 p-5 rounded-full text-primary">
                  <CheckCircle className="h-12 w-12" />
                </div>
              </div>
              <div className="space-y-2">
                <h3 className="text-2xl font-semibold text-foreground">Modo Foco concluído</h3>
                <p className="text-sm text-muted-foreground max-w-md mx-auto">
                  Você passou por todas as pendências da fila. Veja abaixo o que foi feito.
                </p>
              </div>

              {/* Stats Grid */}
              <div className="grid grid-cols-3 gap-3 max-w-md mx-auto bg-muted border border-border rounded-lg p-4 text-xs font-semibold">
                <div>
                  <span className="text-success block text-lg font-semibold">{resolvedCount}</span>
                  <span className="text-muted-foreground">Resolvidos</span>
                </div>
                <div>
                  <span className="text-warning block text-lg font-semibold">{snoozedCount}</span>
                  <span className="text-muted-foreground">Adiados</span>
                </div>
                <div>
                  <span className="text-foreground block text-lg font-semibold">{skippedCount}</span>
                  <span className="text-muted-foreground">Pulados</span>
                </div>
              </div>

              <div className="flex justify-center gap-3 pt-4">
                <Button onClick={onClose} variant="default">
                  Voltar ao painel
                </Button>
              </div>
            </div>
          ) : (
            /* ACTIVE FOCUS STACK CARD */
            <div className="space-y-6">
              {/* Stepper info */}
              <div className="flex justify-between items-center text-xs font-semibold text-muted-foreground">
                <span>Tarefa {queue.position} de {totalTasks}</span>
                <span className="px-2 py-0.5 rounded bg-muted border border-border text-primary">
                  {taskTypeConfig[currentTask.type].label}
                </span>
              </div>

              {/* Active task slider */}
              <div className="relative min-h-[160px] flex items-center">
                <AnimatePresence mode="wait" custom={direction}>
                  <motion.div
                    key={currentTask.id}
                    custom={direction}
                    variants={slideVariants}
                    initial="enter"
                    animate="center"
                    exit="exit"
                    transition={transitions.spring}
                    className="w-full space-y-4"
                  >
                    {/* Task type badge & Client name */}
                    <div className="flex items-start gap-4">
                      <div className={`p-3 rounded-lg border shrink-0 ${taskTypeConfig[currentTask.type].color}`}>
                        {(() => {
                          const IconComponent = taskTypeConfig[currentTask.type].icon;
                          return <IconComponent className="h-6 w-6" />;
                        })()}
                      </div>
                      <div className="space-y-1">
                        <span className="flex items-center gap-1.5 text-xs text-muted-foreground font-semibold">
                          <User className="h-3.5 w-3.5" />
                          {currentTask.clientName}
                        </span>
                        <h3 className="text-xl font-semibold text-foreground tracking-tight leading-snug">
                          {currentTask.title}
                        </h3>
                      </div>
                    </div>

                    <div className="border border-border bg-muted rounded-lg p-4 text-sm text-foreground leading-relaxed">
                      {currentTask.description}
                    </div>

                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground font-semibold font-mono">
                      <Clock className="h-3.5 w-3.5" />
                      Prazo original: {dateBR(currentTask.dueDate)}
                    </div>
                  </motion.div>
                </AnimatePresence>
              </div>

              {/* Action Buttons Grid */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-6 border-t border-border">
                <button
                  onClick={handleResolve}
                  disabled={busy}
                  className="disabled:opacity-60 inline-flex items-center justify-center gap-1.5 rounded-lg bg-success text-success-foreground py-3 text-xs font-semibold hover:bg-success/90 active:scale-98 transition shadow-sm"
                >
                  <CheckCircle className="h-4 w-4" />
                  {taskTypeConfig[currentTask.type].actionLabel}
                </button>
                {/* Certificado não tem "lembrar em" persistido: sem opção de adiar. */}
                {currentTask.type !== 'certificate' && (
                  <button
                    onClick={handleSnooze}
                    disabled={busy}
                    className="disabled:opacity-60 inline-flex items-center justify-center gap-1.5 rounded-lg border border-warning/20 bg-warning/10 text-warning py-3 text-xs font-semibold hover:bg-warning/15 active:scale-98 transition"
                  >
                    <Clock className="h-4 w-4" />
                    Adiar 7 dias
                  </button>
                )}
                <button
                  onClick={handleWaitingClient}
                  disabled={busy}
                  className="disabled:opacity-60 inline-flex items-center justify-center gap-1.5 rounded-lg border border-primary/20 bg-primary/10 text-primary py-3 text-xs font-semibold hover:bg-primary/15 active:scale-98 transition"
                >
                  <Send className="h-4 w-4" />
                  {currentTask.type === 'deadline' ? 'Aguardar cliente' : 'Lembrar por e-mail'}
                </button>
                <button
                  onClick={handleSkip}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-border bg-muted text-foreground py-3 text-xs font-semibold hover:bg-muted/80 active:scale-98 transition"
                >
                  Pular
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </div>
          )}
        </div>
    </Dialog>
  );
}
