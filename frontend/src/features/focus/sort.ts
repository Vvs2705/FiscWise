import type { FocusItem } from './api';

export type SortMode = 'priority' | 'deadline' | 'client';

const RISK_RANK: Record<FocusItem['risk'], number> = { critical: 0, high: 1, medium: 2, low: 3 };

/**
 * Ordem é regra, não IA (FOC-01). "Prioridade" mantém a ordem do servidor:
 * risco, depois prazo, depois cliente. As outras trocam só o primeiro critério.
 */
export function sortFocusItems(items: FocusItem[], mode: SortMode): FocusItem[] {
  const byRisk = (a: FocusItem, b: FocusItem) => RISK_RANK[a.risk] - RISK_RANK[b.risk];
  const byDeadline = (a: FocusItem, b: FocusItem) =>
    (a.deadlineISO ?? '9999-12-31').localeCompare(b.deadlineISO ?? '9999-12-31');
  const byClient = (a: FocusItem, b: FocusItem) => a.client.localeCompare(b.client, 'pt-BR', { sensitivity: 'base' });
  const chains: Record<SortMode, Array<(a: FocusItem, b: FocusItem) => number>> = {
    priority: [byRisk, byDeadline, byClient],
    deadline: [byDeadline, byRisk, byClient],
    client: [byClient, byRisk, byDeadline],
  };
  return [...items].sort((a, b) => {
    for (const compare of chains[mode]) {
      const result = compare(a, b);
      if (result !== 0) return result;
    }
    return 0;
  });
}
