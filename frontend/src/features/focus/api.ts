import { api } from '@/lib/api';
import { isFeatureEnabled } from '@/lib/featureFlags';

export type FocusGroup = 'critical' | 'today' | 'week' | 'waiting_client' | 'waiting_organ';
export type FocusItemType =
  | 'obligation' | 'invoice' | 'guide' | 'ecac'
  | 'document' | 'closing' | 'certificate' | 'power';

/** Um fator da pontuação por regras (PRI-01): prazo, multa estimada ou cliente. */
export interface ScoreReason {
  factor: 'deadline' | 'fine' | 'client';
  points: number;
  max: number;
  label: string;
  legal_basis?: string;
}

export interface FocusItem {
  id: string;
  group: FocusGroup;
  type: FocusItemType;
  title: string;
  client: string;
  competence: string;
  deadline: string;
  /** Prazo em AAAA-MM-DD (para ordenar); null quando o item não tem prazo. */
  deadlineISO: string | null;
  risk: 'critical' | 'high' | 'medium' | 'low';
  status: string;
  responsible: string;
  /** Pontuação de 0 a 100 pela regra fixa (prazo + multa + atrasos do cliente). */
  score: number;
  scoreReasons: ScoreReason[];
  primaryAction: { label: string; href?: string };
  secondaryAction?: { label: string; href?: string };
}

interface ApiFocusItem {
  id: string;
  group: FocusGroup;
  type: FocusItemType;
  title: string;
  client: string;
  competence: string | null;
  deadline: string | null;
  risk: FocusItem['risk'];
  status: string;
  responsible: string;
  score?: number;
  score_reasons?: ScoreReason[];
  primary_action: { label: string; href: string };
  secondary_action?: { label: string; href: string };
}

const MONTH_LABELS = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez'];

function formatCompetence(competence: string | null): string {
  if (!competence || competence.length < 7) return '—';
  const month = Number(competence.slice(5, 7));
  return `${MONTH_LABELS[month - 1] ?? competence}/${competence.slice(0, 4)}`;
}

function formatDeadline(deadline: string | null): string {
  if (!deadline) return '—';
  const today = new Date().toISOString().slice(0, 10);
  if (deadline === today) return 'Hoje';
  const [y, m, d] = deadline.split('-');
  return `${d}/${m}/${y}`;
}

function mapItem(item: ApiFocusItem): FocusItem {
  return {
    id: item.id,
    group: item.group,
    type: item.type,
    title: item.title,
    client: item.client,
    competence: formatCompetence(item.competence),
    deadline: formatDeadline(item.deadline),
    deadlineISO: item.deadline,
    risk: item.risk,
    status: item.status,
    responsible: item.responsible,
    score: item.score ?? 0,
    scoreReasons: item.score_reasons ?? [],
    primaryAction: { label: item.primary_action.label, href: item.primary_action.href },
    secondaryAction: item.secondary_action
      ? { label: item.secondary_action.label, href: item.secondary_action.href }
      : undefined,
  };
}

export async function fetchFocusItems(): Promise<FocusItem[]> {
  const { data } = await api.get<{ items: ApiFocusItem[] }>('/api/v1/focus');
  return data.items.filter(isFocusTypeEnabled).map(mapItem);
}

// Tipos que vêm de módulos ainda em homologação (D-04): fora do Foco e do contador do menu.
const FOCUS_TYPE_FEATURE: Partial<Record<FocusItemType, string>> = {
  invoice: 'feature_nfse',
  ecac: 'feature_ecac',
};

export function isFocusTypeEnabled(item: { type: FocusItemType }): boolean {
  const feature = FOCUS_TYPE_FEATURE[item.type];
  return !feature || isFeatureEnabled(feature);
}

/** Passo do card "Primeiros passos" do painel (PAI-01), marcado pelos dados reais. */
export interface FirstStep {
  id: 'clients' | 'certificate' | 'registry' | 'portal';
  label: string;
  description: string;
  href: string;
  done: boolean;
}

export interface FirstStepsResponse {
  steps: FirstStep[];
  completed: number;
  total: number;
  active_clients: number;
}

export async function fetchFirstSteps(): Promise<FirstStepsResponse> {
  const { data } = await api.get<FirstStepsResponse>('/api/v1/focus/first-steps');
  return data;
}

/** Regras da pontuação do Foco (PRI-01), para "Como a prioridade é calculada". */
export interface ScoreRules {
  max_score: number;
  deadline: { max: number; overdue: number; bands: { up_to_days: number; points: number }[] };
  fine: {
    max: number;
    bands: { from_brl: string; points: number }[];
    without_amount: number;
    late_payment: { rule: string; legal_basis: string };
    mailbox_severity: Record<string, number>;
    table: { code: string; name: string; minimum_brl: string | null; rule: string; legal_basis: string }[];
  };
  client: { max: number; per_overdue_item: number };
  note: string;
}

export async function fetchScoreRules(): Promise<ScoreRules> {
  const { data } = await api.get<ScoreRules>('/api/v1/focus/score-rules');
  return data;
}
