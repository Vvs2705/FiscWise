import type { FocusItem } from './api';

export type SortMode = 'priority' | 'deadline' | 'client';

/**
 * Ordem é regra, não IA (FOC-01 e PRI-01). "Prioridade" mantém a ordem do
 * servidor: pontuação (prazo + multa estimada + atrasos do cliente), depois
 * prazo, depois cliente. As outras trocam só o primeiro critério.
 */
export function sortFocusItems(items: FocusItem[], mode: SortMode): FocusItem[] {
  const byScore = (a: FocusItem, b: FocusItem) => b.score - a.score;
  const byDeadline = (a: FocusItem, b: FocusItem) =>
    (a.deadlineISO ?? '9999-12-31').localeCompare(b.deadlineISO ?? '9999-12-31');
  const byClient = (a: FocusItem, b: FocusItem) => a.client.localeCompare(b.client, 'pt-BR', { sensitivity: 'base' });
  const chains: Record<SortMode, Array<(a: FocusItem, b: FocusItem) => number>> = {
    priority: [byScore, byDeadline, byClient],
    deadline: [byDeadline, byScore, byClient],
    client: [byClient, byScore, byDeadline],
  };
  return [...items].sort((a, b) => {
    for (const compare of chains[mode]) {
      const result = compare(a, b);
      if (result !== 0) return result;
    }
    return 0;
  });
}
