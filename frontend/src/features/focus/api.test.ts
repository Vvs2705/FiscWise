import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe('isFocusTypeEnabled', () => {
  it('em produção tira do Foco as notas e o e-CAC (módulos em homologação)', async () => {
    vi.stubEnv('DEV', false);
    vi.stubEnv('VITE_MODULOS_EM_HOMOLOGACAO', '');
    vi.resetModules();
    const { isFocusTypeEnabled } = await import('./api');
    expect(isFocusTypeEnabled({ type: 'invoice' })).toBe(false);
    expect(isFocusTypeEnabled({ type: 'ecac' })).toBe(false);
    expect(isFocusTypeEnabled({ type: 'obligation' })).toBe(true);
    expect(isFocusTypeEnabled({ type: 'certificate' })).toBe(true);
  });
});
