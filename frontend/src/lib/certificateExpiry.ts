import { daysUntilLocal } from '@/lib/dates';

/**
 * Faixas de vencimento de certificado (CER-01), as mesmas do backend do Foco:
 * até 15 dias é crítico (vermelho), de 16 a 30 dias pede atenção (âmbar).
 */
export const CERT_CRITICAL_DAYS = 15;
export const CERT_WARNING_DAYS = 30;

export type ExpiryBucket = 'expired' | 'critical' | 'warning' | 'ok';

export function expiryBucket(days: number | null | undefined): ExpiryBucket {
  if (days === null || days === undefined) return 'ok';
  if (days < 0) return 'expired';
  if (days <= CERT_CRITICAL_DAYS) return 'critical';
  if (days <= CERT_WARNING_DAYS) return 'warning';
  return 'ok';
}

interface TrackedCertificate {
  valid_until: string;
  status: string;
}

/** Revogado ou já vencido não conta como "vai vencer". */
function isTracked(cert: TrackedCertificate): boolean {
  return cert.status !== 'revoked' && cert.status !== 'expired';
}

export function certificateExpiryCounts(
  certificates: TrackedCertificate[],
  today: Date = new Date(),
): { within15: number; from16to30: number } {
  let within15 = 0;
  let from16to30 = 0;
  for (const cert of certificates) {
    if (!isTracked(cert)) continue;
    const bucket = expiryBucket(daysUntilLocal(cert.valid_until, today));
    if (bucket === 'critical') within15 += 1;
    else if (bucket === 'warning') from16to30 += 1;
  }
  return { within15, from16to30 };
}

/** Filtro "vence em até N dias" da tela de certificados (15, 30 ou 60). */
export function expiresWithin(validUntil: string, maxDays: number, today: Date = new Date()): boolean {
  const days = daysUntilLocal(validUntil, today);
  return days !== null && days >= 0 && days <= maxDays;
}
