// Import relativo: este arquivo é carregado também pelo vite.config.ts (precosHtml), onde o alias @/ não existe.
import type { MotivoBloqueio } from '@/lib/auth';
import type { Plan, UsageItem } from '@/lib/hooks/useSubscription';
import { formatBRL } from '../../lib/format';

/** Rótulos das chaves de `plans.features` (backend). Chave desconhecida é humanizada. */
const FEATURE_LABELS: Record<string, string> = {
  calculator: 'Calculadora fiscal',
  ai_chat: 'IA Fiscal',
  pdf_export: 'Exportação em PDF',
  portal_cliente: 'Portal do cliente',
  obrigacoes: 'Motor de obrigações',
  annual_plan: 'Plano anual',
};

/**
 * Marcas de `plans.features` que não viram item na lista: `enterprise` só
 * identifica o plano e `migration_assisted` prometia um serviço que ainda não
 * tem escopo definido (PLA-02, decisões D-01/D-02).
 */
const HIDDEN_FEATURES = new Set(['ai_chat', 'enterprise', 'migration_assisted']);

/** Canal do botão do Enterprise (decisão D-12: e-mail com assunto preenchido). */
export const CONTACT_EMAIL = 'contato@vstack-solutions.com.br';
export const ENTERPRISE_MAILTO = `mailto:${CONTACT_EMAIL}?subject=Plano%20Enterprise%20FiscWise`;

export function featureLabel(key: string): string {
  if (FEATURE_LABELS[key]) return FEATURE_LABELS[key];
  const text = key.replace(/^feature_/, '').replace(/_/g, ' ').trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Lista de recursos do plano montada só com dados do backend (limites + flags ativas). */
export function planFeatureList(
  plan: Pick<Plan, 'max_clients' | 'max_users' | 'max_ai_calls_month' | 'features'> &
    Partial<Pick<Plan, 'max_documents_per_client'>>,
): string[] {
  const items = [plan.max_clients == null ? 'Clientes ilimitados' : `Até ${plan.max_clients} clientes`];
  // PLA-03 (decisão D-03): o módulo Equipe (N5) existe, então o plano volta a falar em usuários.
  if (plan.max_users == null) items.push('Usuários ilimitados');
  else items.push(plan.max_users === 1 ? '1 usuário' : `Até ${plan.max_users} usuários`);
  if (typeof plan.max_documents_per_client === 'number') {
    items.push(`Até ${plan.max_documents_per_client} documentos por cliente`);
  }
  if (plan.max_ai_calls_month == null) items.push('IA Fiscal sem limite mensal');
  else if (plan.max_ai_calls_month > 0) {
    // Uma cota só (SEC-M4 + IA-01): chat e leitura de documentos contam juntos.
    items.push(`IA Fiscal (${plan.max_ai_calls_month} usos/mês: chat e leitura de documentos)`);
  }

  for (const [key, enabled] of Object.entries(plan.features ?? {})) {
    if (!enabled || HIDDEN_FEATURES.has(key)) continue; // IA já descrita pelo limite acima
    items.push(featureLabel(key));
  }
  return items;
}

/**
 * Recursos que o backend libera por plano (`plans.features`) e a tela de cada um.
 * Sem o recurso, o backend recusa cadastrar/editar com 403 RECURSO_FORA_DO_PLANO.
 */
export const PLAN_ROUTE_FEATURES: Record<string, string> = {
  '/obrigacoes': 'obrigacoes',
  '/portal': 'portal_cliente',
};

/** O plano não tem o recurso só quando o backend diz `false` (sem a chave = liberado, igual ao backend). */
export function planLacksFeature(
  features: Record<string, boolean> | null | undefined,
  key: string,
): boolean {
  return !!features && features[key] === false;
}

/** Texto aprovado de cada plano (mesmo da página inicial). O do banco é só reserva. */
const PLAN_COPY: Record<string, string> = {
  essencial: 'Para escritórios pequenos: calendário de obrigações, Foco do dia e cofre de certificados.',
  intermediario: 'Para escritórios em crescimento: portal do cliente, calendário de obrigações e IA fiscal.',
  premium: 'Sem limite de clientes, com dossiê em PDF e IA fiscal sem limite mensal.',
  enterprise: 'Para redes e grandes escritórios, com contrato personalizado.',
};

export function planDescription(plan: Pick<Plan, 'slug' | 'description'>): string | null {
  return PLAN_COPY[plan.slug] ?? plan.description ?? null;
}

/** Plano Gratuito antigo (não existe mais: hoje há teste grátis de 14 dias). */
export function isLegacyFreePlan(plan: Pick<Plan, 'price_monthly'> & { slug?: string }): boolean {
  return plan.slug === 'free' || (plan.price_monthly !== null && Number(plan.price_monthly) === 0);
}

/**
 * Ordem da vitrine: pagos do mais barato ao mais caro, "sob consulta" por último.
 * O plano Gratuito antigo fica de fora (foi trocado pelo teste grátis de 14 dias).
 */
export function sortPlans<T extends Pick<Plan, 'price_monthly'> & { slug?: string }>(plans: T[]): T[] {
  const key = (p: T) => (p.price_monthly === null ? Number.POSITIVE_INFINITY : Number(p.price_monthly));
  return plans.filter((p) => !isLegacyFreePlan(p)).sort((a, b) => key(a) - key(b));
}

/** Preço vindo do backend; nenhum número fixo no frontend. Sem preço = sob consulta. */
export function formatPlanPrice(price: number | string | null | undefined): string {
  if (price === null || price === undefined) return 'Sob consulta';
  if (Number(price) === 0) return 'Grátis';
  return `${formatBRL(price)}/mês`;
}

/** Saldo de IA do mês a partir do uso do plano (GET /subscription/usage). */
export type AiRemaining = number | 'unlimited' | null;

export function aiRemainingFromUsage(item: UsageItem | null | undefined): AiRemaining {
  if (!item) return null;
  if (item.limit === null) return 'unlimited';
  return Math.max(item.limit - item.used, 0);
}

export function aiQuotaLabel(remaining: AiRemaining): string {
  if (remaining === null) return 'Conferindo o saldo de IA...';
  if (remaining === 'unlimited') return 'IA sem limite mensal';
  return remaining === 1 ? '1 uso de IA restante este mês' : `${remaining} usos de IA restantes este mês`;
}

/** PLA-05: título da faixa de só leitura pela causa do bloqueio. */
const TITULO_BLOQUEIO: Record<MotivoBloqueio, string> = {
  teste_encerrado: 'Seu teste acabou.',
  pagamento_em_atraso: 'O pagamento da assinatura não foi aprovado.',
  assinatura_suspensa: 'Sua assinatura está suspensa.',
  periodo_encerrado: 'O período pago terminou.',
};

export function tituloBloqueio(motivo: MotivoBloqueio | null | undefined): string {
  return (motivo && TITULO_BLOQUEIO[motivo]) || TITULO_BLOQUEIO.teste_encerrado;
}

/**
 * O que muda ao descer de plano, para avisar antes da troca. Nada é apagado:
 * acima do limite o escritório só deixa de cadastrar novos até voltar a caber,
 * e recurso que o plano novo não tem fica só para consulta.
 */
export function avisosDaTroca(
  atual: (Pick<Plan, 'max_ai_calls_month' | 'features'> & Partial<Pick<Plan, 'max_documents_per_client'>>) | null | undefined,
  alvo: Pick<Plan, 'max_clients' | 'max_users' | 'max_ai_calls_month' | 'features'> &
    Partial<Pick<Plan, 'max_documents_per_client'>>,
  uso: { clients: UsageItem; users: UsageItem } | null | undefined,
): string[] {
  const avisos: string[] = [];
  if (uso && alvo.max_clients != null && uso.clients.used > alvo.max_clients) {
    avisos.push(
      `Você tem ${uso.clients.used} clientes ativos e o plano novo vai até ${alvo.max_clients}. ` +
        'Nenhum cliente é apagado, mas não dá para cadastrar novos até ficar dentro do limite.',
    );
  }
  if (uso && alvo.max_users != null && uso.users.used > alvo.max_users) {
    avisos.push(
      `Sua equipe tem ${uso.users.used} pessoas e o plano novo vai até ${alvo.max_users}. ` +
        'Ninguém perde o acesso, mas não dá para convidar novas pessoas até ficar dentro do limite.',
    );
  }
  const docsAtual = atual?.max_documents_per_client;
  if (
    typeof alvo.max_documents_per_client === 'number' &&
    (docsAtual == null || docsAtual > alvo.max_documents_per_client)
  ) {
    avisos.push(`O plano novo guarda até ${alvo.max_documents_per_client} documentos por cliente.`);
  }
  if (alvo.max_ai_calls_month != null && atual?.max_ai_calls_month == null) {
    avisos.push(
      alvo.max_ai_calls_month > 0
        ? `A IA Fiscal passa a ter ${alvo.max_ai_calls_month} usos por mês.`
        : 'A IA Fiscal deixa de estar disponível.',
    );
  }
  for (const [key, ligado] of Object.entries(atual?.features ?? {})) {
    if (!ligado || HIDDEN_FEATURES.has(key) || key === 'annual_plan') continue;
    if (alvo.features?.[key] === false) {
      avisos.push(`${featureLabel(key)} não faz parte do plano novo.`);
    }
  }
  return avisos;
}
