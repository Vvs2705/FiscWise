import { describe, expect, it } from 'vitest';
import type { FocusItem } from './api';
import { sortFocusItems } from './sort';

function item(id: string, score: number, deadlineISO: string | null, client: string): FocusItem {
  return {
    id, score, deadlineISO, client, risk: 'medium', scoreReasons: [],
    group: 'week', type: 'obligation', title: id, competence: '—', deadline: deadlineISO ?? '—',
    status: 'pending', responsible: 'Você', primaryAction: { label: 'Ver', href: '/obrigacoes' },
  };
}

const items = [
  item('a', 30, '2026-12-20', 'Beta'),
  item('b', 90, '2026-12-30', 'Zeta'),
  item('c', 30, '2026-12-16', 'Alfa'),
  item('d', 30, '2026-12-16', 'alfa B'),
  item('e', 60, null, 'Gama'),
];

describe('sortFocusItems (FOC-01, PRI-01)', () => {
  it('prioridade: pontuação, depois prazo, depois cliente', () => {
    expect(sortFocusItems(items, 'priority').map((i) => i.id)).toEqual(['b', 'e', 'c', 'd', 'a']);
  });

  it('prazo primeiro, sem prazo no fim', () => {
    expect(sortFocusItems(items, 'deadline').map((i) => i.id)).toEqual(['c', 'd', 'a', 'b', 'e']);
  });

  it('cliente em ordem alfabética, sem diferenciar maiúscula', () => {
    expect(sortFocusItems(items, 'client').map((i) => i.id)).toEqual(['c', 'd', 'a', 'e', 'b']);
  });

  it('não altera a lista original', () => {
    const copy = [...items];
    sortFocusItems(items, 'client');
    expect(items).toEqual(copy);
  });
});
