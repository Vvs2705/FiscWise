import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

async function loadNavigation(prod: boolean) {
  vi.stubEnv('DEV', !prod);
  vi.stubEnv('VITE_MODULOS_EM_HOMOLOGACAO', '');
  vi.resetModules();
  return import('./navigation');
}

const hrefs = (groups: { items: { href: string }[] }[]) => groups.flatMap((g) => g.items.map((i) => i.href));

describe('visibleNavGroups', () => {
  it('em produção tira do menu os 4 módulos em homologação', async () => {
    const { visibleNavGroups } = await loadNavigation(true);
    const all = hrefs(visibleNavGroups());
    for (const href of ['/notas-fiscais', '/ecac', '/caixa-postal-fiscal', '/whatsapp']) {
      expect(all).not.toContain(href);
    }
    expect(all).toContain('/procuracoes');
    expect(all).toContain('/guias');
  });

  it('no dev mostra os módulos (homologação)', async () => {
    const { visibleNavGroups } = await loadNavigation(false);
    expect(hrefs(visibleNavGroups())).toEqual(expect.arrayContaining(['/notas-fiscais', '/ecac', '/whatsapp']));
  });

  it('a Calculadora e IA aparece no grupo Financeiro', async () => {
    const { navGroups } = await loadNavigation(true);
    const financeiro = navGroups.find((g) => g.label === 'Financeiro');
    expect(financeiro?.items.map((i) => [i.name, i.href])).toContainEqual(['Calculadora e IA', '/calculadora']);
  });
});
