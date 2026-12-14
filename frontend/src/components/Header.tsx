import { useMemo } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { CreditCard, LogOut, Search } from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { ThemeToggle } from '@/components/ThemeToggle';
import { PageHelp } from '@/components/PageHelp';
import { Button } from './ui/Button';
import { SyncIndicator } from './SyncIndicator';
import { InstallAppButton } from './InstallAppButton';
import { useSyncStore } from '@/lib/offline/status';
import { useSubscriptionUsage, useTenantInfo } from '@/lib/hooks/useSubscription';
import { cn } from '@/lib/utils';
import { useConfirm } from '@/components/ui/ConfirmDialog';

/** Títulos das rotas reais do App. Subrotas herdam pelo prefixo (ex.: /clientes/:id). */
const sectionTitles: ReadonlyArray<readonly [string, string]> = [
  ['/painel', 'Painel'],
  ['/foco', 'Foco de hoje'],
  ['/clientes', 'Clientes'],
  ['/fechamento', 'Fechamento mensal'],
  ['/obrigacoes', 'Obrigações'],
  ['/documentos', 'Documentos'],
  ['/notas-fiscais', 'Notas fiscais'],
  ['/ecac', 'Central e-CAC'],
  ['/guias', 'Guias e pagamentos'],
  ['/caixa-postal-fiscal', 'Caixa postal fiscal'],
  ['/procuracoes', 'Procurações'],
  ['/certificados', 'Certificados'],
  ['/financeiro', 'Financeiro'],
  ['/whatsapp', 'WhatsApp'],
  ['/portal', 'Portal do cliente'],
  ['/relatorios', 'Relatórios'],
  ['/minicurso', 'Minicurso FiscWise'],
  ['/configuracoes', 'Configurações'],
  ['/sincronizacao', 'Sincronização'],
  ['/calculadora', 'Calculadora e IA'],
];

/** Abre a busca global: o mesmo atalho do teclado, que a casca já escuta (AppShell). */
function openSearch() {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }));
}

function getSectionTitle(pathname: string): string {
  const match = sectionTitles.find(
    ([prefix]) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  return match?.[1] ?? 'FiscWise';
}

export function Header() {
  const { user, logout } = useAuthStore();
  const location = useLocation();
  const pendingChanges = useSyncStore((s) => s.pending + s.errors);
  const { confirm, confirmDialog } = useConfirm();

  // Logout explícito apaga o banco local: avisar se há alterações não enviadas.
  const handleLogout = async () => {
    if (
      pendingChanges > 0 &&
      !(await confirm({
        title: 'Sair e apagar as alterações não enviadas?',
        description:
          `Há ${pendingChanges} ${pendingChanges === 1 ? 'alteração não sincronizada' : 'alterações não sincronizadas'} neste dispositivo. ` +
          'Ao sair, elas serão apagadas.',
        confirmLabel: 'Sair mesmo assim',
        destructive: true,
      }))
    ) {
      return;
    }
    logout();
  };

  // Botão sempre visível de plano: "Assinar" no teste grátis ou sem plano,
  // "Meu plano" com assinatura paga.
  const { data: usage } = useSubscriptionUsage();
  const { data: tenant } = useTenantInfo();
  const planSlug = (usage as { plan_slug?: string } | undefined)?.plan_slug;
  const isPaidPlan = !!planSlug && planSlug !== 'free' && !tenant?.em_teste && !tenant?.acesso_expirado;

  const sectionTitle = useMemo(() => getSectionTitle(location.pathname), [location.pathname]);

  /* Iniciais do nome do usuário para o avatar */
  const initials = useMemo(() => {
    const name = user?.full_name ?? user?.email ?? '';
    return name
      .split(' ')
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0].toUpperCase())
      .join('');
  }, [user]);

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-card px-4 md:px-6">
      {/* Esquerda: título da seção. Do md para cima o PageHeader da tela já mostra o título. */}
      <h2 className="min-w-0 truncate text-base font-semibold text-foreground md:hidden">{sectionTitle}</h2>

      {/* Direita: controles */}
      <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
        {/* Busca global (Ctrl+K): só para a equipe do escritório */}
        {user?.role && user.role !== 'client' && (
          <button
            type="button"
            onClick={openSearch}
            aria-label="Buscar (Ctrl+K)"
            title="Buscar (Ctrl+K)"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            <Search className="h-4 w-4" aria-hidden="true" />
          </button>
        )}

        {/* Indicador permanente de sincronização (offline-first) */}
        <SyncIndicator />

        {/* Instalar no computador/celular: some quando já está instalado */}
        {/* No celular o atalho de instalar fica em Configurações (falta espaço no topo). */}
        <InstallAppButton
          label="Instalar app"
          className="hidden h-8 sm:inline-flex border border-primary/40 bg-card px-2 text-sm text-primary hover:bg-accent sm:px-3"
        />

        <PageHelp />

        <ThemeToggle />

        {user?.role === 'owner' && (
        <Link
          to="/assinatura"
          data-tour="meu-plano"
          aria-label={isPaidPlan ? 'Meu plano: contratar, trocar ou cancelar' : 'Assinar um plano'}
          className={cn(
            'inline-flex h-9 items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors duration-150',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
            isPaidPlan
              ? 'border border-input bg-card text-foreground hover:bg-muted'
              : 'bg-primary text-primary-foreground hover:bg-primary/90',
          )}
        >
          <CreditCard className="h-4 w-4" aria-hidden="true" />
          <span className="hidden sm:inline">{isPaidPlan ? 'Meu plano' : 'Assinar'}</span>
        </Link>
        )}

        <div className="mx-1 hidden h-6 w-px bg-border sm:block" aria-hidden="true" />

        {/* Usuário */}
        <div className="flex min-w-0 items-center gap-2">
          <div
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary"
            aria-hidden="true"
          >
            {initials}
          </div>
          {user?.email && (
            <span className="hidden max-w-48 truncate text-sm text-muted-foreground lg:inline">
              {user.email}
            </span>
          )}
        </div>

        <Button
          variant="ghost"
          size="sm"
          onClick={handleLogout}
          aria-label="Sair da conta"
          className="text-muted-foreground hover:text-foreground"
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          <span className="hidden sm:inline">Sair</span>
        </Button>
      </div>
      {confirmDialog}
    </header>
  );
}
