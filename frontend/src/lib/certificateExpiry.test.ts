import { describe, expect, it } from 'vitest';
import { certificateExpiryCounts, expiresWithin, expiryBucket } from './certificateExpiry';

const today = new Date(2026, 11, 14); // 14/12/2026, horário local

function inDays(n: number): string {
  const d = new Date(today);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

describe('expiryBucket (CER-01)', () => {
  it('até 15 dias é crítico, 16 a 30 é atenção', () => {
    expect(expiryBucket(-1)).toBe('expired');
    expect(expiryBucket(0)).toBe('critical');
    expect(expiryBucket(15)).toBe('critical');
    expect(expiryBucket(16)).toBe('warning');
    expect(expiryBucket(30)).toBe('warning');
    expect(expiryBucket(31)).toBe('ok');
    expect(expiryBucket(null)).toBe('ok');
  });
});

describe('certificateExpiryCounts', () => {
  it('conta por faixa e ignora revogado e vencido', () => {
    const counts = certificateExpiryCounts(
      [
        { valid_until: inDays(3), status: 'valid' },
        { valid_until: inDays(15), status: 'expiring' },
        { valid_until: inDays(16), status: 'valid' },
        { valid_until: inDays(30), status: 'valid' },
        { valid_until: inDays(45), status: 'valid' },
        { valid_until: inDays(5), status: 'revoked' },
        { valid_until: inDays(-2), status: 'valid' },
      ],
      today,
    );
    expect(counts).toEqual({ within15: 2, from16to30: 2 });
  });
});

describe('expiresWithin', () => {
  it('filtra 15, 30 e 60 dias sem incluir vencidos', () => {
    expect(expiresWithin(inDays(15), 15, today)).toBe(true);
    expect(expiresWithin(inDays(16), 15, today)).toBe(false);
    expect(expiresWithin(inDays(60), 60, today)).toBe(true);
    expect(expiresWithin(inDays(-1), 60, today)).toBe(false);
  });
});
