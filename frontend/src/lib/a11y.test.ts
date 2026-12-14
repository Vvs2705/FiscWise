import { describe, expect, it, vi } from 'vitest';
import type { KeyboardEvent } from 'react';
import { clicavelPorTeclado } from './a11y';

function tecla(key: string) {
  return { key, preventDefault: vi.fn() } as unknown as KeyboardEvent<HTMLElement>;
}

describe('clicavelPorTeclado (A11Y-03)', () => {
  it('dá papel de botão e entra na ordem do Tab', () => {
    const props = clicavelPorTeclado(() => {});
    expect(props.role).toBe('button');
    expect(props.tabIndex).toBe(0);
  });

  it('Enter e Espaço acionam a ação; outras teclas não', () => {
    const acao = vi.fn();
    const { onKeyDown } = clicavelPorTeclado(acao);
    const enter = tecla('Enter');
    onKeyDown(enter);
    onKeyDown(tecla(' '));
    onKeyDown(tecla('a'));
    expect(acao).toHaveBeenCalledTimes(2);
    expect(enter.preventDefault).toHaveBeenCalled();
  });
});
