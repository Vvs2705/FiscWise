/**
 * Formatos de exibição do FiscWise (FIN-01): moeda num formato só.
 *
 * - `formatBRL` mostra um valor pronto ("R$ 1.234,56"). Use em texto e toast;
 *   em tela, prefira o componente `<Money>` (mono + tabular-nums).
 * - `maskBRLInput` é a máscara de campo: formata enquanto a pessoa digita,
 *   com os centavos entrando pela direita ("123456" → "1.234,56").
 * - `parseBRL` lê o texto mascarado de volta para número.
 */

const BRL = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const BRL_PLAIN = new Intl.NumberFormat('pt-BR', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

type MoneyInput = string | number | null | undefined;

function toNumber(value: MoneyInput): number {
  if (value === null || value === undefined || value === '') return 0;
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) ? n : 0;
}

/** Valor em reais com símbolo: `formatBRL(1234.5)` → "R$ 1.234,50". */
export function formatBRL(value: MoneyInput): string {
  return BRL.format(toNumber(value));
}

/** Máscara de campo de moeda (sem símbolo), aplicada a cada tecla. */
export function maskBRLInput(value: MoneyInput): string {
  if (value === null || value === undefined || value === '') return '';
  const digits =
    typeof value === 'number' ? value.toFixed(2).replace(/\D/g, '') : value.toString().replace(/\D/g, '');
  if (!digits) return '';
  return BRL_PLAIN.format(parseInt(digits, 10) / 100);
}

/** Lê "1.234,56" (ou número) de volta para 1234.56. */
export function parseBRL(value: MoneyInput): number {
  if (value === null || value === undefined || value === '') return 0;
  if (typeof value === 'number') return value;
  const parsed = parseFloat(value.replace(/\./g, '').replace(',', '.'));
  return Number.isNaN(parsed) ? 0 : parsed;
}
