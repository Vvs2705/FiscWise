import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  SECURE_NOTES_PREFIX,
  apagarNotasSeguras,
  apagarTodasNotasSeguras,
  carregarNotasSeguras,
  textoExportacaoNotas,
} from './secureNotesLegacy';

describe('notas seguras retiradas (SEG-01, D-02b)', () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      get length() {
        return store.size;
      },
      key: (i: number) => Array.from(store.keys())[i] ?? null,
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it('lê as notas antigas de um cliente', () => {
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t1_c1`, JSON.stringify([{ id: '1', label: 'Gov.br — Senha', value: 'x' }]));
    expect(carregarNotasSeguras('t1', 'c1')).toHaveLength(1);
    expect(carregarNotasSeguras('t1', 'c2')).toEqual([]);
  });

  it('ignora conteúdo corrompido', () => {
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t1_c1`, '{quebrado');
    expect(carregarNotasSeguras('t1', 'c1')).toEqual([]);
  });

  it('apaga as notas de um cliente', () => {
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t1_c1`, '[]');
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t1_c2`, '[]');
    apagarNotasSeguras('t1', 'c1');
    expect(localStorage.getItem(`${SECURE_NOTES_PREFIX}t1_c1`)).toBeNull();
    expect(localStorage.getItem(`${SECURE_NOTES_PREFIX}t1_c2`)).not.toBeNull();
  });

  it('o logout apaga todas as notas e nada mais', () => {
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t1_c1`, '[]');
    localStorage.setItem(`${SECURE_NOTES_PREFIX}t2_c9`, '[]');
    localStorage.setItem('fiscwise_last_tenant_id', 't1');
    apagarTodasNotasSeguras();
    expect(localStorage.getItem(`${SECURE_NOTES_PREFIX}t1_c1`)).toBeNull();
    expect(localStorage.getItem(`${SECURE_NOTES_PREFIX}t2_c9`)).toBeNull();
    expect(localStorage.getItem('fiscwise_last_tenant_id')).toBe('t1');
  });

  it('a exportação traz rótulo e valor de cada nota', () => {
    const texto = textoExportacaoNotas('Cliente X', [{ id: '1', label: 'e-CAC — Senha', value: 'abc' }]);
    expect(texto).toContain('Cliente X');
    expect(texto).toContain('e-CAC — Senha: abc');
  });
});
