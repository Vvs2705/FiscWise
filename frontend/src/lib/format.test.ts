import { describe, expect, it } from 'vitest';
import { formatBRL, maskBRLInput, parseBRL } from './format';

// Intl usa espaço sem quebra (U+00A0) entre "R$" e o número.
const norm = (s: string) => s.replace(/\u00a0/g, ' ');

describe('formatBRL', () => {
  it('formata número como moeda brasileira', () => {
    expect(norm(formatBRL(1234.5))).toBe('R$ 1.234,50');
  });

  it('aceita texto numérico vindo da API (Decimal serializado)', () => {
    expect(norm(formatBRL('980.10'))).toBe('R$ 980,10');
  });

  it('trata nulo, vazio e lixo como zero', () => {
    expect(norm(formatBRL(null))).toBe('R$ 0,00');
    expect(norm(formatBRL(undefined))).toBe('R$ 0,00');
    expect(norm(formatBRL(''))).toBe('R$ 0,00');
    expect(norm(formatBRL('abc'))).toBe('R$ 0,00');
  });

  it('mostra negativo com sinal', () => {
    expect(norm(formatBRL(-10))).toBe('-R$ 10,00');
  });
});

describe('maskBRLInput', () => {
  it('formata enquanto a pessoa digita (centavos à direita)', () => {
    expect(maskBRLInput('1')).toBe('0,01');
    expect(maskBRLInput('123456')).toBe('1.234,56');
    expect(maskBRLInput('R$ 1.234,56')).toBe('1.234,56');
  });

  it('aceita número e devolve com duas casas', () => {
    expect(maskBRLInput(1500)).toBe('1.500,00');
  });

  it('devolve vazio para vazio', () => {
    expect(maskBRLInput('')).toBe('');
    expect(maskBRLInput(null)).toBe('');
  });
});

describe('parseBRL', () => {
  it('lê o texto mascarado de volta para número', () => {
    expect(parseBRL('1.234,56')).toBe(1234.56);
    expect(parseBRL('')).toBe(0);
    expect(parseBRL(42)).toBe(42);
  });
});
