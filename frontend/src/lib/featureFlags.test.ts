import { afterEach, describe, expect, it, vi } from 'vitest';
import { modulosEmHomologacaoLigados } from './featureFlags';

describe('modulosEmHomologacaoLigados', () => {
  it('fica desligado no build de produção', () => {
    expect(modulosEmHomologacaoLigados({ DEV: false })).toBe(false);
    expect(modulosEmHomologacaoLigados({ DEV: false, VITE_MODULOS_EM_HOMOLOGACAO: 'false' })).toBe(false);
  });

  it('liga no dev e no build de homologação', () => {
    expect(modulosEmHomologacaoLigados({ DEV: true })).toBe(true);
    expect(modulosEmHomologacaoLigados({ DEV: false, VITE_MODULOS_EM_HOMOLOGACAO: 'true' })).toBe(true);
  });
});

describe('flags no build de produção', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  async function loadProd() {
    vi.stubEnv('DEV', false);
    vi.stubEnv('VITE_MODULOS_EM_HOMOLOGACAO', '');
    vi.resetModules();
    return import('./featureFlags');
  }

  it('desliga NFS-e, e-CAC, Caixa Postal e WhatsApp', async () => {
    const { isFeatureEnabled } = await loadProd();
    for (const f of ['feature_nfse', 'feature_ecac', 'feature_fiscal_mailbox', 'feature_whatsapp']) {
      expect(isFeatureEnabled(f), f).toBe(false);
    }
    expect(isFeatureEnabled('feature_powers_of_attorney')).toBe(true);
    expect(isFeatureEnabled('feature_certificates')).toBe(true);
  });

  it('bloqueia a rota e as subrotas dos módulos desligados', async () => {
    const { isRouteEnabled } = await loadProd();
    expect(isRouteEnabled('/notas-fiscais')).toBe(false);
    expect(isRouteEnabled('/notas-fiscais/nova')).toBe(false);
    expect(isRouteEnabled('/ecac')).toBe(false);
    expect(isRouteEnabled('/caixa-postal-fiscal')).toBe(false);
    expect(isRouteEnabled('/whatsapp')).toBe(false);
    expect(isRouteEnabled('/procuracoes')).toBe(true);
    expect(isRouteEnabled('/configuracoes?aba=plano')).toBe(true);
  });
});
