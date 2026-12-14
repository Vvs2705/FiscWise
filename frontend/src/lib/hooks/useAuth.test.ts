// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { destinoAposEntrar } from './useAuth';

describe('destinoAposEntrar (LOG-04)', () => {
  it('volta para a página pedida antes do login', () => {
    expect(destinoAposEntrar('?next=%2Fclientes%3Faba%3D2')).toBe('/clientes?aba=2');
  });

  it('recusa destino fora do app', () => {
    expect(destinoAposEntrar('?next=https%3A%2F%2Fevil.example')).toBe('/painel');
    expect(destinoAposEntrar('?next=%2F%2Fevil.example')).toBe('/painel');
    expect(destinoAposEntrar('?next=%2F%5Cevil.example')).toBe('/painel');
  });

  it('mantém a contratação do plano vinda da página inicial', () => {
    expect(destinoAposEntrar('?plano=premium')).toBe('/assinatura?plano=premium');
  });

  it('sem nada, vai ao painel', () => {
    expect(destinoAposEntrar('')).toBe('/painel');
  });
});
