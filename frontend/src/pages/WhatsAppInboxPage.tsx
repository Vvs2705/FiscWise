import { useState, useEffect, useRef } from 'react';
import {
  Search,
  SendHorizontal,
  Link2,
  CalendarPlus,
  Paperclip,
  FileText,
  Image,
  Bot,
  CheckCircle,
  AlertCircle,
  ExternalLink,
  MessageSquare,
} from 'lucide-react';
import { toast } from 'sonner';
import { SimulationNotice } from '@/components/ui/OperationalStates';
import { PageHeader } from '@/components/ui/PageHeader';
import { safeHref } from '@/lib/safeHref';
import { WhatsAppConexaoCard } from '@/components/WhatsAppConexaoCard';
import {
  useWhatsAppInboxes,
  useWhatsAppMessages,
  useSendWhatsAppMessage,
  useLinkInboxClient,
  useConvertMessageToTask,
  WhatsAppMessage,
  useSendWhatsAppTemplate,
} from '@/lib/hooks/useWhatsApp';
import { useClients } from '@/lib/hooks/useOperations';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Dialog } from '@/components/ui/Dialog';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { getApiErrorMessage } from '@/lib/api';
import { addLocalDays, toLocalISODate } from '@/lib/dates';
import { LoadingState } from '@/components/ui/OperationalStates';
import { clicavelPorTeclado } from '@/lib/a11y';

export function WhatsAppInboxPage() {
  const [selectedInboxId, setSelectedInboxId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [messageText, setMessageText] = useState('');
  const [showLinkModal, setShowLinkModal] = useState(false);
  const [showTaskModal, setShowTaskModal] = useState(false);
  
  // Link Client state
  const [targetClientId, setTargetClientId] = useState<string>('');
  
  // Task conversion state
  const [selectedMessage, setSelectedMessage] = useState<WhatsAppMessage | null>(null);
  const [taskTitle, setTaskTitle] = useState('');
  const [taskDueDate, setTaskDueDate] = useState('');
  const [taskPriority, setTaskPriority] = useState('medium');

  // WhatsApp Hook queries
  const { data: inboxes = [], isLoading: loadingInboxes } = useWhatsAppInboxes();
  const { data: messages = [], isLoading: loadingMessages } = useWhatsAppMessages(selectedInboxId || undefined);
  const { data: clients = [] } = useClients();

  // Selected Inbox Object
  const selectedInbox = inboxes.find((i) => i.id === selectedInboxId) || null;

  // Scroll ref for chat messages
  const chatBottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (chatBottomRef.current) {
      chatBottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages]);

  // Mutations
  const sendMutation = useSendWhatsAppMessage(selectedInboxId || '');
  const templateMutation = useSendWhatsAppTemplate(selectedInboxId || '');
  const [templateName, setTemplateName] = useState('');
  const [templateParams, setTemplateParams] = useState('');
  // WhatsApp oficial: passadas 24 h da última mensagem do cliente, a Meta só
  // aceita modelo aprovado (WPP-01).
  const foraDaJanela = !!selectedInbox && selectedInbox.simulated === false && !selectedInbox.janela_aberta;

  const handleSendTemplate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!templateName.trim() || !selectedInboxId) return;
    const parametros = templateParams
      .split('|')
      .map((p) => p.trim())
      .filter(Boolean);
    try {
      const enviada = await templateMutation.mutateAsync({ nome: templateName.trim(), parametros });
      if (enviada.status === 'failed') {
        toast.error(enviada.error_message ?? 'A Meta não aceitou o modelo.');
        return;
      }
      setTemplateName('');
      setTemplateParams('');
    } catch (err: unknown) {
      toast.error(getApiErrorMessage(err, 'Falha ao enviar o modelo.'));
    }
  };
  const linkMutation = useLinkInboxClient(selectedInboxId || '');
  const convertTaskMutation = useConvertMessageToTask();

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!messageText.trim() || !selectedInboxId) return;

    try {
      await sendMutation.mutateAsync({
        body: messageText,
        message_type: 'text',
      });
      setMessageText('');
    } catch (err: unknown) {
      toast.error(
        `Erro ao enviar mensagem: ${getApiErrorMessage(err, 'Falha ao enviar mensagem.')}`
      );
    }
  };

  const handleLinkClient = async () => {
    if (!selectedInboxId) return;
    try {
      await linkMutation.mutateAsync(targetClientId || null);
      toast.success(targetClientId ? 'Conversa vinculada com sucesso!' : 'Conversa desvinculada com sucesso!');
      setShowLinkModal(false);
    } catch (err: unknown) {
      toast.error(
        `Erro ao vincular cliente: ${getApiErrorMessage(err, 'Falha ao vincular cliente.')}`
      );
    }
  };

  const handleConvertTask = async () => {
    if (!selectedMessage) return;
    try {
      await convertTaskMutation.mutateAsync({
        messageId: selectedMessage.id,
        title: taskTitle,
        due_date: taskDueDate,
        priority: taskPriority,
      });
      toast.success('Mensagem convertida em tarefa contábil com sucesso!');
      setShowTaskModal(false);
    } catch (err: unknown) {
      toast.error(
        `Erro ao criar tarefa: ${getApiErrorMessage(err, 'Falha ao criar tarefa.')}`
      );
    }
  };

  const openTaskModal = (msg: WhatsAppMessage) => {
    setSelectedMessage(msg);
    setTaskTitle(msg.body ? msg.body.substring(0, 50) + (msg.body.length > 50 ? '...' : '') : 'Ajustar pendência contábil');
    setTaskDueDate(toLocalISODate(addLocalDays(new Date(), 2))); // Default 2 days from now
    setTaskPriority('medium');
    setShowTaskModal(true);
  };

  // Filter inboxes based on query
  const abrirConversa = (inbox: (typeof inboxes)[number]) => {
    setSelectedInboxId(inbox.id);
    setTargetClientId(inbox.client_id || '');
  };

  const filteredInboxes = inboxes.filter((i) => {
    const name = i.customer_name?.toLowerCase() || '';
    const phone = i.phone_number.toLowerCase();
    const query = searchQuery.toLowerCase();
    return name.includes(query) || phone.includes(query);
  });

  const getInitials = (name: string) => {
    if (!name) return 'U';
    return name.split(' ').map((n) => n[0]).slice(0, 2).join('').toUpperCase();
  };

  // Fast Quick Reply Template Dispatcher
  const insertTemplate = (templateType: 'das' | 'docs' | 'certificado') => {
    if (!selectedInbox) return;
    const clientName = selectedInbox.customer_name || 'Prezado(a)';
    let text = '';
    if (templateType === 'das') {
      text = `Olá ${clientName}, sua guia DAS mensal já está disponível para pagamento em seu portal FiscWise.`;
    } else if (templateType === 'docs') {
      text = `Olá ${clientName}, constatamos a ausência de documentos obrigatórios para fechamento deste mês. Por favor, envie os arquivos pendentes.`;
    } else if (templateType === 'certificado') {
      text = `Olá ${clientName}, informamos que seu certificado digital A1 está próximo do vencimento. Favor providenciar a renovação.`;
    }
    setMessageText(text);
  };

  return (
    <div className="space-y-3">
      <PageHeader
        title="WhatsApp"
        subtitle="Conversas com os clientes, respostas prontas e tarefas a partir das mensagens."
        icon={<MessageSquare className="h-5 w-5" aria-hidden="true" />}
        className="pb-1"
      />
      <WhatsAppConexaoCard />
      {(inboxes.length === 0 || inboxes.some((i) => i.simulated !== false)) && (
        <SimulationNotice>
          O WhatsApp oficial do escritório ainda não está conectado. Mensagens enviadas daqui ficam como
          “simuladas” (ou “não enviadas”) e não chegam ao cliente.
        </SimulationNotice>
      )}
    <div className="flex h-[calc(100vh-12rem)] gap-5 overflow-hidden">
      {/* LEFT COLUMN: INBOX THREADS */}
      <Card className="flex w-80 shrink-0 flex-col overflow-hidden">
        <div className="border-b border-border p-4 space-y-3">
          <h2 className="text-sm font-semibold text-foreground">
            Conversas
          </h2>
          <div className="relative">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <input aria-label="Buscar contatos"
              type="text"
              placeholder="Buscar contatos..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-lg border border-border bg-card py-2 pl-9 pr-4 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary focus:border-transparent"
            />
          </div>
        </div>

        {/* THREADS LIST */}
        <div className="flex-1 overflow-y-auto divide-y divide-border scrollbar">
          {loadingInboxes ? (
            <LoadingState />
          ) : filteredInboxes.length === 0 ? (
            <div className="flex h-32 flex-col items-center justify-center text-muted-foreground p-4 text-center">
              <p className="text-xs">Nenhuma conversa encontrada.</p>
            </div>
          ) : (
            filteredInboxes.map((inbox) => {
              const isSelected = inbox.id === selectedInboxId;
              return (
                <div
                  key={inbox.id}
                  onClick={() => abrirConversa(inbox)}
                  {...clicavelPorTeclado(() => abrirConversa(inbox))}
                  aria-current={isSelected ? 'true' : undefined}
                  className={`flex cursor-pointer items-start gap-3 p-4 transition-colors hover:bg-muted ${
                    isSelected ? 'bg-muted border-l-2 border-primary' : ''
                  }`}
                >
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-muted-foreground">
                    {getInitials(inbox.customer_name || '')}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between">
                      <p className="truncate text-xs font-semibold text-foreground">
                        {inbox.customer_name}
                      </p>
                      {inbox.last_message_at && (
                        <span className="text-xs text-muted-foreground">
                          {new Date(inbox.last_message_at).toLocaleTimeString([], {
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                      )}
                    </div>
                    <p className="truncate text-xs text-muted-foreground mt-0.5">
                      {inbox.last_message_preview || 'Nenhuma mensagem'}
                    </p>
                    <div className="flex items-center justify-between mt-1">
                      <span className="text-xs text-muted-foreground font-mono">
                        +{inbox.phone_number}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {inbox.client_id ? (
                          <Badge variant="success" className="text-xs py-0 px-1 shrink-0">
                            Vinculado
                          </Badge>
                        ) : (
                          <Badge variant="warning" className="text-xs py-0 px-1 shrink-0">
                            Sem Cliente
                          </Badge>
                        )}
                        {inbox.unread_count > 0 && (
                          <span className="flex h-4 w-4 items-center justify-center rounded-full bg-success text-xs font-semibold text-success-foreground">
                            {inbox.unread_count}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </Card>

      {/* RIGHT COLUMN: ACTIVE CONVERSATION */}
      <Card className="flex flex-1 flex-col overflow-hidden">
        {selectedInbox ? (
          <>
            {/* CONVERSATION HEADER */}
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-muted text-xs font-semibold text-muted-foreground">
                  {getInitials(selectedInbox.customer_name || '')}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-xs font-semibold text-foreground">
                      {selectedInbox.customer_name}
                    </h3>
                    <span className="text-xs text-muted-foreground font-mono">
                      (+{selectedInbox.phone_number})
                    </span>
                  </div>
                  <div className="flex items-center gap-2 mt-0.5">
                    {selectedInbox.client_id ? (
                      <span className="text-xs text-success flex items-center gap-1">
                        <CheckCircle className="h-3 w-3" />
                        Cliente vinculado
                      </span>
                    ) : (
                      <span className="text-xs text-warning flex items-center gap-1">
                        <AlertCircle className="h-3 w-3" />
                        Sem cliente vinculado
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* ACTIONS */}
              <div className="flex gap-2">
                <Button
                  onClick={() => setShowLinkModal(true)}
                  variant="ghost"
                  className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-muted border border-border"
                >
                  <Link2 className="h-3.5 w-3.5" />
                  Vincular Cliente
                </Button>
                {selectedInbox.client_id && (
                  <Button
                    onClick={() => {
                      window.open(`/clientes/${selectedInbox.client_id}`, '_blank');
                    }}
                    variant="ghost"
                    className="h-8 gap-1.5 text-xs text-muted-foreground hover:bg-muted border border-border"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Ver Cadastro
                  </Button>
                )}
              </div>
            </div>

            {/* MESSAGES THREAD SCROLLABLE BODY */}
            <div className="flex-1 overflow-y-auto p-6 space-y-4 bg-background scrollbar">
              {loadingMessages ? (
                <LoadingState />
              ) : messages.length === 0 ? (
                <div className="flex h-full flex-col items-center justify-center text-muted-foreground">
                  <Bot className="h-8 w-8 text-muted-foreground mb-2" />
                  <p className="text-xs">Nenhuma mensagem neste chat.</p>
                  <p className="text-xs text-muted-foreground mt-1">
                    Envie uma mensagem abaixo para iniciar.
                  </p>
                </div>
              ) : (
                messages.map((msg) => {
                  const isOutbound = msg.direction === 'outbound';
                  return (
                    <div
                      key={msg.id}
                      className={`group flex ${isOutbound ? 'justify-end' : 'justify-start'}`}
                    >
                      <div className="flex max-w-[70%] flex-col gap-1 relative">
                        <div
                          className={`rounded-lg px-4 py-2.5 text-xs shadow-sm border ${
                            isOutbound
                              ? 'bg-accent border-primary/20 text-foreground'
                              : 'bg-card border-border text-foreground'
                          }`}
                        >
                          {/* SENDER LABEL (IF INBOUND AND NAME EXISTS) */}
                          {!isOutbound && msg.sender_name && (
                            <p className="font-semibold text-xs text-primary mb-1">
                              {msg.sender_name}
                            </p>
                          )}

                          {/* BODY MESSAGE */}
                          {msg.body && <p className="whitespace-pre-wrap leading-relaxed">{msg.body}</p>}

                          {/* MEDIA ANEXO IF DOCUMENT/IMAGE */}
                          {msg.media_url && (
                            <div className="mt-2 rounded-lg bg-background p-3 border border-border space-y-2">
                              <div className="flex items-center gap-2">
                                {msg.message_type === 'image' ? (
                                  <Image className="h-4 w-4 text-success" />
                                ) : (
                                  <FileText className="h-4 w-4 text-success" />
                                )}
                                <span className="text-xs truncate text-muted-foreground font-medium">
                                  {msg.body || 'Arquivo recebido'}
                                </span>
                              </div>
                              <div className="flex gap-2">
                                {safeHref(msg.media_url) && (
                                  <a
                                    href={safeHref(msg.media_url)}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-xs font-semibold text-primary hover:underline flex items-center gap-1"
                                  >
                                    <Paperclip className="h-3 w-3" />
                                    Baixar Arquivo
                                  </a>
                                )}
                                <Badge variant="success" className="text-xs py-0 px-1 flex items-center gap-1 select-none">
                                  <CheckCircle className="h-2 w-2" />
                                  Coletado Auto
                                </Badge>
                              </div>
                            </div>
                          )}

                          {/* FOOTER BUBBLE INFO */}
                          <div className="flex items-center justify-end gap-1.5 mt-1 text-xs text-muted-foreground">
                            <span>
                              {new Date(msg.created_at).toLocaleTimeString([], {
                                hour: '2-digit',
                                minute: '2-digit',
                              })}
                            </span>
                            {isOutbound && msg.status === 'simulated' && (
                              <span className="font-semibold text-warning">· simulada</span>
                            )}
                            {isOutbound && msg.status === 'failed' && (
                              <span className="font-semibold text-destructive" title={msg.error_message ?? undefined}>
                                · não enviada
                              </span>
                            )}
                          </div>
                        </div>

                        {/* HOVER CONVERT MESSAGE TO TASK BUTTON */}
                        {!isOutbound && (
                          <div className="absolute right-0 top-1/2 -translate-y-1/2 translate-x-8 opacity-0 transition-opacity group-hover:opacity-100">
                            <button
                              onClick={() => openTaskModal(msg)}
                              title="Converter em Tarefa da Agenda"
                              className="flex h-6 w-6 items-center justify-center rounded-full bg-muted hover:bg-accent text-primary border border-border hover:border-primary/40 transition-colors shadow"
                              aria-label="Converter em Tarefa da Agenda"
                            >
                              <CalendarPlus className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })
              )}
              <div ref={chatBottomRef} />
            </div>

            {/* QUICK TEMPLATE SHORTCUT BAR */}
            <div className="border-t border-border px-6 py-2 bg-card flex items-center gap-2">
              <span className="text-xs text-muted-foreground font-semibold">
                Respostas rápidas:
              </span>
              <button
                onClick={() => insertTemplate('das')}
                className="text-xs bg-muted hover:bg-accent text-muted-foreground px-2 py-1 rounded-lg border border-border transition-colors"
              >
                Guia DAS
              </button>
              <button
                onClick={() => insertTemplate('docs')}
                className="text-xs bg-muted hover:bg-accent text-muted-foreground px-2 py-1 rounded-lg border border-border transition-colors"
              >
                Cobrar Documentos
              </button>
              <button
                onClick={() => insertTemplate('certificado')}
                className="text-xs bg-muted hover:bg-accent text-muted-foreground px-2 py-1 rounded-lg border border-border transition-colors"
              >
                Certificado Digital
              </button>
            </div>

            {/* COMPOSE TEXT INPUT FOOTER */}
            {foraDaJanela ? (
            <div className="border-t border-border p-4 bg-card space-y-2">
              <p className="text-xs text-muted-foreground" role="status">
                Passaram mais de 24 horas desde a última mensagem do cliente. Pela regra da Meta, agora só
                dá para enviar um modelo aprovado. Quando o cliente responder, a conversa livre volta.
              </p>
              <form onSubmit={handleSendTemplate} className="flex flex-wrap gap-2">
                <input
                  type="text"
                  aria-label="Nome do modelo aprovado"
                  placeholder="Nome do modelo (ex.: lembrete_guia)"
                  value={templateName}
                  onChange={(e) => setTemplateName(e.target.value)}
                  className="flex-1 min-w-40 rounded-lg border border-border bg-card px-4 py-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary focus:border-transparent"
                />
                <input
                  type="text"
                  aria-label="Parâmetros do modelo, separados por barra vertical"
                  placeholder="Parâmetros, separados por |"
                  value={templateParams}
                  onChange={(e) => setTemplateParams(e.target.value)}
                  className="flex-1 min-w-40 rounded-lg border border-border bg-card px-4 py-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary focus:border-transparent"
                />
                <Button type="submit" disabled={!templateName.trim() || templateMutation.isPending} className="shrink-0">
                  Enviar modelo
                </Button>
              </form>
            </div>
            ) : (
            <div className="border-t border-border p-4 bg-card">
              <form onSubmit={handleSendMessage} className="flex gap-2">
                <input aria-label="Mensagem"
                  type="text"
                  placeholder="Escreva uma mensagem..."
                  value={messageText}
                  onChange={(e) => setMessageText(e.target.value)}
                  className="flex-1 rounded-lg border border-border bg-card px-4 py-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary focus:border-transparent"
                />
                <Button
                  type="submit"
                  disabled={!messageText.trim() || sendMutation.isPending}
                  className="rounded-lg px-4 bg-success text-success-foreground hover:bg-success/90 shrink-0"
                  aria-label="Enviar mensagem"
                >
                  <SendHorizontal className="h-4 w-4" aria-hidden="true" />
                </Button>
              </form>
            </div>
            )}
          </>
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center text-muted-foreground">
            <Bot className="h-10 w-10 text-muted-foreground mb-2" />
            <h3 className="text-xs font-semibold text-muted-foreground">
              Nenhuma conversa selecionada
            </h3>
            <p className="text-xs text-muted-foreground mt-1 max-w-xs text-center">
              Selecione um contato na barra lateral esquerda para visualizar o histórico de mensagens e iniciar o atendimento contábil via WhatsApp.
            </p>
          </div>
        )}
      </Card>

      {/* ─── LINK CLIENT DIALOG ────────────────────────────────────────────────── */}
      <Dialog
        open={showLinkModal}
        onClose={() => setShowLinkModal(false)}
        title="Vincular Conversa a um Cliente"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setShowLinkModal(false)}>
              Cancelar
            </Button>
            <Button
              className="bg-success text-success-foreground hover:bg-success/90"
              onClick={handleLinkClient}
              disabled={linkMutation.isPending}
            >
              Vincular
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          <p className="text-xs text-muted-foreground">
            Vincular esta conversa a um cliente contábil permite arquivar automaticamente os documentos enviados por ele e associar prazos de entrega e relatórios.
          </p>
          <FormField label="Selecione o Cliente" htmlFor="link_client_id">
            <Select
              id="link_client_id"
              value={targetClientId}
              onChange={(e) => setTargetClientId(e.target.value)}
            >
              <option value="">-- Desvincular Conversa --</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} (CNPJ: {c.document || 'N/D'})
                </option>
              ))}
            </Select>
          </FormField>
        </div>
      </Dialog>

      {/* ─── CONVERT MESSAGE TO TASK DIALOG ────────────────────────────────────── */}
      <Dialog
        open={showTaskModal}
        onClose={() => setShowTaskModal(false)}
        title="Criar Tarefa a partir de Mensagem"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setShowTaskModal(false)}>
              Cancelar
            </Button>
            <Button
              className="bg-success text-success-foreground hover:bg-success/90"
              onClick={handleConvertTask}
              disabled={convertTaskMutation.isPending}
            >
              Criar Tarefa
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          <p className="text-xs text-muted-foreground leading-relaxed">
            Isto criará um prazo operacional na agenda de prazos do cliente. O corpo da mensagem será copiado como descrição detalhada da tarefa.
          </p>
          <div className="rounded-lg border border-border bg-card p-3 text-xs text-muted-foreground font-mono italic">
            "{selectedMessage?.body}"
          </div>
          <FormField label="Título da Tarefa" htmlFor="task_title">
            <Input
              id="task_title"
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              placeholder="Ex: Enviar folha de pagamento"
            />
          </FormField>
          <div className="grid grid-cols-2 gap-4">
            <FormField label="Data de Vencimento" htmlFor="task_due_date">
              <Input
                id="task_due_date"
                type="date"
                value={taskDueDate}
                onChange={(e) => setTaskDueDate(e.target.value)}
              />
            </FormField>
            <FormField label="Prioridade" htmlFor="task_priority">
              <Select
                id="task_priority"
                value={taskPriority}
                onChange={(e) => setTaskPriority(e.target.value)}
              >
                <option value="low">Baixa</option>
                <option value="medium">Média</option>
                <option value="high">Alta</option>
              </Select>
            </FormField>
          </div>
        </div>
      </Dialog>
    </div>
    </div>
  );
}
