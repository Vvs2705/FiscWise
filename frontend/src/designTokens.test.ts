import { describe, expect, it } from 'vitest';

/**
 * DS-07: trava do sistema de design (docs/audit/SISTEMA_DE_DESIGN.md).
 * Varre o código das telas e reprova classe fora do sistema. Para liberar um
 * caso de verdade, mude o sistema de design primeiro, depois esta lista.
 */
const arquivos = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

interface Regra {
  nome: string;
  padrao: RegExp;
  /** Arquivos onde a classe é permitida. */
  exceto?: (arquivo: string) => boolean;
}

const REGRAS: Regra[] = [
  { nome: 'peso acima de 600 (use font-semibold)', padrao: /\bfont-(bold|extrabold|black)\b/g },
  { nome: 'texto de 8 a 10px (use text-xs)', padrao: /\btext-\[(8|9|10)(\.\d+)?px\]/g },
  {
    nome: 'raio acima de 12px (use rounded-lg)',
    padrao: /\brounded(-[trbl]{1,2})?-(xl|2xl|3xl|\[(1[3-9]|[2-9]\d)px\])/g,
  },
  { nome: 'transition-all (use transition-colors/opacity/transform)', padrao: /\btransition-all\b/g },
  { nome: 'duração de 300 ms ou mais (use as de lib/motion.ts)', padrao: /\bduration-([3-9]\d{2}|\d{4,})\b/g },
  {
    nome: 'animate-pulse fora de components/ui (loop só em spinner e skeleton)',
    padrao: /\banimate-pulse\b/g,
    exceto: (f) => f.startsWith('./components/ui/'),
  },
  {
    nome: 'cinza do Tailwind fora de print: (use os tokens)',
    padrao: /(?<!print:)\b(bg|text|border|ring|divide|from|to|via)-(gray|slate|zinc|neutral|stone)-\d/g,
  },
  { nome: 'backdrop-blur', padrao: /\bbackdrop-blur/g },
  {
    nome: 'gradiente fora da logo',
    padrao: /\bbg-gradient-|linear-gradient\(|radial-gradient\(/g,
    exceto: (f) => f === './components/Logo.tsx',
  },
];

function ocorrencias(regra: Regra): string[] {
  const achados: string[] = [];
  for (const [arquivo, codigo] of Object.entries(arquivos)) {
    if (regra.exceto?.(arquivo)) continue;
    const linhas = codigo.split('\n');
    linhas.forEach((linha, i) => {
      for (const m of linha.matchAll(regra.padrao)) achados.push(`${arquivo}:${i + 1} ${m[0]}`);
    });
  }
  return achados;
}

describe('sistema de design (DS-07)', () => {
  it('a varredura enxerga as telas', () => {
    expect(Object.keys(arquivos).length).toBeGreaterThan(100);
    expect(Object.keys(arquivos)).toContain('./pages/LoginPage.tsx');
  });

  for (const regra of REGRAS) {
    it(`sem ${regra.nome}`, () => {
      expect(ocorrencias(regra)).toEqual([]);
    });
  }
});
