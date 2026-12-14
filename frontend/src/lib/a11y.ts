import type { KeyboardEvent } from 'react';

/**
 * A11Y-03: elemento que não é <button> mas recebe clique (linha de lista,
 * área de soltar arquivo, card) precisa de papel de botão, Tab e Enter/Espaço.
 * Prefira <button>; use isto quando o elemento precisa continuar um <div>.
 */
export function clicavelPorTeclado(acao: (e: KeyboardEvent<HTMLElement>) => void) {
  return {
    role: 'button' as const,
    tabIndex: 0,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        acao(e);
      }
    },
  };
}
