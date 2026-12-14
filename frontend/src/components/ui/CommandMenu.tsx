import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Command } from 'cmdk';
import { Search, User, FileText, Calendar, Plus, Settings, Receipt, MessageSquare } from 'lucide-react';
import { useClients } from '@/lib/hooks/useOperations';
import { isFeatureEnabled } from '@/lib/featureFlags';
import { visibleNavGroups } from '@/lib/navigation';
import { Dialog } from '@/components/ui/Dialog';

const ITEM_CLASS =
  'flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm text-foreground transition-colors duration-100 data-[selected=true]:bg-accent data-[selected=true]:text-accent-foreground';
const GROUP_CLASS =
  'px-1 py-1.5 text-xs font-medium text-muted-foreground [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pb-1';
const KBD_CLASS = 'rounded-sm border border-border bg-card px-1 font-mono text-[11px]';

export function CommandMenu() {
  const [open, setOpen] = useState(false);
  const { data: clients } = useClients();
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);

  // Ctrl+K / Cmd+K abre e fecha (o botão "Buscar" do topo manda o mesmo atalho).
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((value) => !value);
      }
    };
    document.addEventListener('keydown', down);
    return () => document.removeEventListener('keydown', down);
  }, []);

  // O Dialog foca o primeiro botão; a busca começa no campo de texto.
  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  const runCommand = (command: () => void) => {
    setOpen(false);
    command();
  };

  const quickActions = [
    { label: 'Cadastrar novo cliente', icon: Plus, run: () => navigate('/clientes', { state: { openCreate: true } }) },
    { label: 'Enviar documento fiscal', icon: FileText, run: () => navigate('/documentos', { state: { openCreate: true } }) },
    ...(isFeatureEnabled('feature_whatsapp')
      ? [{ label: 'Abrir WhatsApp', icon: MessageSquare, run: () => navigate('/whatsapp') }]
      : []),
    { label: 'Ver obrigações', icon: Calendar, run: () => navigate('/obrigacoes') },
    { label: 'Abrir financeiro', icon: Receipt, run: () => navigate('/financeiro') },
    { label: 'Configurações', icon: Settings, run: () => navigate('/configuracoes') },
  ];

  const goTo = visibleNavGroups().flatMap((g) => g.items.map((item) => ({ ...item, group: g.label })));

  return (
    <Dialog
      open={open}
      onClose={() => setOpen(false)}
      title="Buscar"
      className="max-w-lg"
      footer={
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            <kbd className={KBD_CLASS}>Esc</kbd> fecha
          </span>
          <span className="flex items-center gap-1">
            Navegue com <kbd className={KBD_CLASS}>↑</kbd> <kbd className={KBD_CLASS}>↓</kbd>
          </span>
        </div>
      }
    >
      <Command label="Buscar clientes, telas e ações" className="flex flex-col">
        <div className="flex items-center rounded-md border border-input px-3 py-2">
          <Search className="mr-2 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <Command.Input
            ref={inputRef}
            placeholder="Busque clientes, telas ou ações"
            className="h-6 w-full bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
          />
        </div>

        <Command.List className="mt-2 max-h-[45vh] overflow-y-auto scrollbar">
          <Command.Empty className="py-6 text-center text-sm text-muted-foreground">
            Nenhum resultado encontrado.
          </Command.Empty>

          <Command.Group heading="Ações rápidas" className={GROUP_CLASS}>
            {quickActions.map((action) => (
              <Command.Item key={action.label} onSelect={() => runCommand(action.run)} className={ITEM_CLASS}>
                <action.icon className="h-4 w-4" aria-hidden="true" />
                <span>{action.label}</span>
              </Command.Item>
            ))}
          </Command.Group>

          <Command.Group heading="Ir para" className={`mt-2 ${GROUP_CLASS}`}>
            {goTo.map((item) => (
              <Command.Item
                key={item.href}
                value={`${item.name} ${item.group}`}
                onSelect={() => runCommand(() => navigate(item.href))}
                className={ITEM_CLASS}
              >
                <item.icon className="h-4 w-4" aria-hidden="true" />
                <span>{item.name}</span>
              </Command.Item>
            ))}
          </Command.Group>

          {clients && clients.length > 0 && (
            <Command.Group heading="Clientes" className={`mt-2 ${GROUP_CLASS}`}>
              {clients.map((client) => (
                <Command.Item
                  key={client.id}
                  value={`${client.name} ${client.document ?? ''} ${client.id}`}
                  onSelect={() => runCommand(() => navigate(`/clientes?id=${client.id}`))}
                  className={ITEM_CLASS}
                >
                  <User className="h-4 w-4" aria-hidden="true" />
                  <div className="flex min-w-0 flex-col">
                    <span className="truncate font-medium">{client.name}</span>
                    <span className="truncate font-mono text-xs text-muted-foreground">
                      {client.document || 'Sem CPF/CNPJ'}
                    </span>
                  </div>
                </Command.Item>
              ))}
            </Command.Group>
          )}
        </Command.List>
      </Command>
    </Dialog>
  );
}
