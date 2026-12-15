// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { dateBR } from './useOperations';

describe('dateBR', () => {
  it('formata data pura sem mexer no dia', () => {
    expect(dateBR('2026-12-13')).toBe('13/12/2026');
  });

  it('formata data-hora ISO (paid_at da API) no dia de Brasília, sem "Invalid Date"', () => {
    expect(dateBR('2026-12-14T12:00:00+00:00')).toBe('14/12/2026');
    expect(dateBR('2026-12-14T01:30:00Z')).toBe('13/12/2026');
  });

  it('devolve traço para vazio ou valor inválido', () => {
    expect(dateBR(null)).toBe('-');
    expect(dateBR('')).toBe('-');
    expect(dateBR('abc')).toBe('-');
  });
});
