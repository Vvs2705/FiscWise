import { describe, expect, it } from 'vitest';
import {
  ENTERPRISE_MAILTO,
  aiQuotaLabel,
  aiRemainingFromUsage,
  avisosDaTroca,
  PLAN_ROUTE_FEATURES,
  featureLabel,
  formatPlanPrice,
  planDescription,
  planFeatureList,
  planLacksFeature,
  tituloBloqueio,
} from './planFeatures';

describe('planFeatureList', () => {
  it('monta a lista a partir dos limites e flags do backend', () => {
    const list = planFeatureList({
      max_clients: 80,
      max_users: 5,
      max_ai_calls_month: 20,
      features: { calculator: true, ai_chat: true, pdf_export: false, portal_cliente: true },
    });
    expect(list).toEqual([
      'Até 80 clientes',
      'Até 5 usuários',
      'IA Fiscal (20 usos/mês: chat e leitura de documentos)',
      'Calculadora fiscal',
      'Portal do cliente',
    ]);
  });

  it('ilimitado quando o limite é nulo e sem IA quando é zero', () => {
    expect(planFeatureList({ max_clients: null, max_users: null, max_ai_calls_month: null, features: null })).toEqual([
      'Clientes ilimitados',
      'Usuários ilimitados',
      'IA Fiscal sem limite mensal',
    ]);
    expect(planFeatureList({ max_clients: 10, max_users: 2, max_ai_calls_month: 0, features: {} })).toEqual([
      'Até 10 clientes',
      'Até 2 usuários',
    ]);
  });

  it('humaniza chave desconhecida', () => {
    expect(featureLabel('feature_nova_coisa')).toBe('Nova coisa');
  });
});

describe('formatPlanPrice', () => {
  it('usa o número do backend', () => {
    expect(formatPlanPrice(0)).toBe('Grátis');
    expect(formatPlanPrice(null)).toBe('Sob consulta');
    expect(formatPlanPrice(123.5)).toMatch(/123,50\/mês$/);
  });
});

describe('planLacksFeature', () => {
  it('só marca fora do plano quando o backend diz false', () => {
    expect(planLacksFeature({ portal_cliente: false }, 'portal_cliente')).toBe(true);
    expect(planLacksFeature({ portal_cliente: true }, 'portal_cliente')).toBe(false);
    // Sem a chave ou sem dados: liberado (mesma regra do backend).
    expect(planLacksFeature({ calculator: true }, 'obrigacoes')).toBe(false);
    expect(planLacksFeature(undefined, 'obrigacoes')).toBe(false);
  });

  it('liga as telas de Obrigações e Portal aos recursos do plano', () => {
    expect(PLAN_ROUTE_FEATURES['/obrigacoes']).toBe('obrigacoes');
    expect(PLAN_ROUTE_FEATURES['/portal']).toBe('portal_cliente');
  });
});

describe('planFeatureList com limite de documentos', () => {
  it('mostra o limite de documentos por cliente quando o plano tem', () => {
    const list = planFeatureList({
      max_clients: 80,
      max_users: 5,
      max_ai_calls_month: 20,
      max_documents_per_client: 100,
      features: {},
    });
    expect(list).toContain('Até 100 documentos por cliente');
    expect(planFeatureList({ max_clients: null, max_users: null, max_ai_calls_month: null, max_documents_per_client: null, features: {} }))
      .not.toContain(expect.stringContaining('documentos'));
  });
});

describe('ofertas sem lastro (PLA-02, PLA-03)', () => {
  it('volta a falar em usuários com o módulo Equipe no ar (D-03)', () => {
    expect(planFeatureList({ max_clients: 80, max_users: 5, max_ai_calls_month: 20, features: {} })).toContain('Até 5 usuários');
    expect(planFeatureList({ max_clients: 80, max_users: 1, max_ai_calls_month: 20, features: {} })).toContain('1 usuário');
  });

  it('Enterprise sem SLA dedicado, migração assistida nem "recursos para grandes escritórios"', () => {
    const list = planFeatureList({
      max_clients: null,
      max_users: null,
      max_ai_calls_month: null,
      features: { enterprise: true, migration_assisted: true, pdf_export: true },
    });
    const texto = list.join(' ') + ' ' + planDescription({ slug: 'enterprise', description: 'SLA dedicado' });
    expect(texto).not.toMatch(/SLA|migra[cç][aã]o assistida|grandes escrit[oó]rios:/i);
    expect(planDescription({ slug: 'enterprise', description: null })).toBe(
      'Para redes e grandes escritórios, com contrato personalizado.',
    );
    expect(list).toContain('Exportação em PDF');
  });

  it('botão do Enterprise abre e-mail com assunto preenchido', () => {
    expect(ENTERPRISE_MAILTO).toBe('mailto:contato@vstack-solutions.com.br?subject=Plano%20Enterprise%20FiscWise');
  });
});

describe('saldo de IA (IA-01)', () => {
  it('lê o saldo do uso do plano, sem número fixo', () => {
    expect(aiRemainingFromUsage({ used: 3, limit: 20, percent: 15 })).toBe(17);
    expect(aiRemainingFromUsage({ used: 30, limit: 20, percent: 100 })).toBe(0);
    expect(aiRemainingFromUsage({ used: 3, limit: null, percent: null })).toBe('unlimited');
    expect(aiRemainingFromUsage(undefined)).toBeNull();
  });

  it('rótulo do saldo', () => {
    expect(aiQuotaLabel(17)).toBe('17 usos de IA restantes este mês');
    expect(aiQuotaLabel(1)).toBe('1 uso de IA restante este mês');
    expect(aiQuotaLabel('unlimited')).toBe('IA sem limite mensal');
    expect(aiQuotaLabel(null)).toBe('Conferindo o saldo de IA...');
  });
});

describe('faixa de conta só leitura (PLA-05)', () => {
  it('diz a causa do bloqueio', () => {
    expect(tituloBloqueio('teste_encerrado')).toBe('Seu teste acabou.');
    expect(tituloBloqueio('pagamento_em_atraso')).toBe('O pagamento da assinatura não foi aprovado.');
    expect(tituloBloqueio('assinatura_suspensa')).toBe('Sua assinatura está suspensa.');
    expect(tituloBloqueio('periodo_encerrado')).toBe('O período pago terminou.');
  });

  it('sem causa informada, mantém o texto do teste', () => {
    expect(tituloBloqueio(undefined)).toBe('Seu teste acabou.');
    expect(tituloBloqueio(null)).toBe('Seu teste acabou.');
  });
});

describe('avisos ao descer de plano', () => {
  const premium = {
    max_ai_calls_month: null,
    max_documents_per_client: null,
    features: { pdf_export: true, portal_cliente: true, ai_chat: true },
  };
  const intermediario = {
    max_clients: 80,
    max_users: 5,
    max_ai_calls_month: 20,
    max_documents_per_client: 100,
    features: { pdf_export: false, portal_cliente: true, ai_chat: true },
  };
  const uso = (clientes: number, usuarios: number) => ({
    clients: { used: clientes, limit: null, percent: null },
    users: { used: usuarios, limit: null, percent: null },
  });

  it('avisa limite passado, IA, documentos e recurso que sai', () => {
    const avisos = avisosDaTroca(premium, intermediario, uso(120, 7));
    expect(avisos.some((a) => a.includes('120 clientes ativos') && a.includes('até 80'))).toBe(true);
    expect(avisos.some((a) => a.includes('7 pessoas'))).toBe(true);
    expect(avisos).toContain('A IA Fiscal passa a ter 20 usos por mês.');
    expect(avisos).toContain('O plano novo guarda até 100 documentos por cliente.');
    expect(avisos).toContain('Exportação em PDF não faz parte do plano novo.');
  });

  it('dentro dos limites não fala de clientes nem de equipe', () => {
    const avisos = avisosDaTroca(premium, intermediario, uso(30, 2));
    expect(avisos.some((a) => a.includes('clientes ativos'))).toBe(false);
    expect(avisos.some((a) => a.includes('pessoas'))).toBe(false);
  });
});
