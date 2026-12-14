// Funções utilitárias de feature flags — exportadas separadamente para compatibilidade com react-refresh

/**
 * Módulos que ainda dependem de contrato ou homologação externa (NFS-e, e-CAC,
 * Caixa Postal e WhatsApp oficial). Decisão D-04: em produção somem do menu,
 * da busca, do widget do cliente e do Foco, e a rota direta volta ao painel.
 * Ficam ligados no `npm run dev` e num build de homologação com
 * VITE_MODULOS_EM_HOMOLOGACAO=true (lá o SimulationNotice continua avisando).
 */
export const MODULOS_EM_HOMOLOGACAO = [
  'feature_nfse',
  'feature_ecac',
  'feature_fiscal_mailbox',
  'feature_whatsapp',
] as const;

export function modulosEmHomologacaoLigados(
  env: { DEV?: boolean; VITE_MODULOS_EM_HOMOLOGACAO?: string } = import.meta.env,
): boolean {
  return Boolean(env.DEV) || env.VITE_MODULOS_EM_HOMOLOGACAO === 'true';
}

const homologacao = modulosEmHomologacaoLigados();

const ENABLED_FEATURES: Record<string, boolean> = {
  feature_nfse: homologacao,
  feature_ecac: homologacao,
  feature_certificates: true,
  feature_powers_of_attorney: true,
  feature_fiscal_guides: true,
  feature_fiscal_mailbox: homologacao,
  feature_monthly_closing: true,
  feature_fiscal_dossier: true,
  feature_whatsapp: homologacao,
  feature_public_api: false,
  feature_portal_client: true,
  feature_reports: true,
  feature_teams: false,
  feature_advanced_audit: false,
};

/** Rota do app → flag que a liga. Rotas fora daqui não dependem de flag. */
export const ROUTE_FEATURES: Readonly<Record<string, string>> = {
  '/notas-fiscais': 'feature_nfse',
  '/ecac': 'feature_ecac',
  '/caixa-postal-fiscal': 'feature_fiscal_mailbox',
  '/whatsapp': 'feature_whatsapp',
};

export function useFeatureEnabled(feature: string): boolean {
  return ENABLED_FEATURES[feature] ?? false;
}

export function isFeatureEnabled(feature: string): boolean {
  return ENABLED_FEATURES[feature] ?? false;
}

/** A rota (ou subrota, ex.: /notas-fiscais/nova) está disponível nesta versão? */
export function isRouteEnabled(href: string): boolean {
  const path = href.split('?')[0];
  const prefix = Object.keys(ROUTE_FEATURES).find((p) => path === p || path.startsWith(`${p}/`));
  return prefix ? isFeatureEnabled(ROUTE_FEATURES[prefix]) : true;
}

export { ENABLED_FEATURES };
