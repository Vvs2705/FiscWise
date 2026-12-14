import {
  LayoutDashboard,
  Target,
  UsersRound,
  CalendarCheck2,
  FileText,
  ShieldCheck,
  Coins,
  ListChecks,
  FolderKanban,
  Mail,
  Fingerprint,
  ReceiptText,
  MessageSquare,
  Globe,
  BarChart3,
  Settings,
  RefreshCw,
  Wallet,
  GraduationCap,
  CreditCard,
  Scale,
  Library,
  Calculator,
} from 'lucide-react';
import { isRouteEnabled } from '@/lib/featureFlags';

export type NavItem = {
  name: string;
  href: string;
  icon: React.ElementType;
  badge?: string;
  badgeVariant?: 'danger' | 'warning' | 'primary';
  /** Uso menos frequente: fica recolhido atrás de "Mais" (sempre visível no menu de ícones). */
  rare?: boolean;
};

export type NavGroup = {
  label: string;
  items: NavItem[];
};

/*
 * Menu por tarefa (6 grupos). É a fonte única do menu lateral e do grupo
 * "Ir para" da busca (Ctrl+K). Itens `rare` ficam recolhidos em "Mais"; o grupo
 * abre sozinho quando a rota ativa está entre eles.
 */
export const navGroups: NavGroup[] = [
  {
    label: 'Hoje',
    items: [
      { name: 'Painel',        href: '/painel',    icon: LayoutDashboard },
      { name: 'Foco de hoje',  href: '/foco',      icon: Target },
    ],
  },
  {
    label: 'Clientes',
    items: [
      { name: 'Clientes',          href: '/clientes',     icon: UsersRound },
      { name: 'Documentos',        href: '/documentos',   icon: FolderKanban },
      { name: 'Portal do cliente', href: '/portal',       icon: Globe },
      { name: 'Certificados',      href: '/certificados', icon: Fingerprint },
      { name: 'Procurações',       href: '/procuracoes',  icon: FileText, rare: true },
      { name: 'WhatsApp',          href: '/whatsapp',     icon: MessageSquare, rare: true },
    ],
  },
  {
    label: 'Notas e obrigações',
    items: [
      { name: 'Obrigações',          href: '/obrigacoes',       icon: ListChecks },
      { name: 'Fechamento mensal',   href: '/fechamento',       icon: CalendarCheck2 },
      { name: 'Notas fiscais',       href: '/notas-fiscais',    icon: ReceiptText },
      { name: 'Guias e pagamentos',  href: '/guias',            icon: Coins },
      { name: 'Central e-CAC',       href: '/ecac',             icon: ShieldCheck, rare: true },
      { name: 'Caixa postal fiscal', href: '/caixa-postal-fiscal', icon: Mail, rare: true },
      { name: 'Ajustes fiscais',     href: '/ajustes-fiscais',  icon: Scale, rare: true },
    ],
  },
  {
    label: 'Financeiro',
    items: [
      { name: 'Financeiro',        href: '/financeiro',  icon: Wallet },
      { name: 'Relatórios',        href: '/relatorios',  icon: BarChart3 },
      { name: 'Calculadora e IA',  href: '/calculadora', icon: Calculator },
    ],
  },
  {
    label: 'Aprender',
    items: [
      { name: 'Minicurso',            href: '/minicurso',                           icon: GraduationCap },
      { name: 'Base de conhecimento', href: '/configuracoes?aba=base_conhecimento', icon: Library },
    ],
  },
  {
    label: 'Conta e sistema',
    items: [
      { name: 'Configurações',      href: '/configuracoes', icon: Settings },
      { name: 'Plano e assinatura', href: '/assinatura',    icon: CreditCard },
      { name: 'Sincronização',      href: '/sincronizacao', icon: RefreshCw, rare: true },
    ],
  },
];

/** Menu sem os módulos desligados nesta versão (D-04: somem do menu e da busca). */
export function visibleNavGroups(groups: NavGroup[] = navGroups): NavGroup[] {
  return groups
    .map((g) => ({ ...g, items: g.items.filter((i) => isRouteEnabled(i.href)) }))
    .filter((g) => g.items.length > 0);
}
