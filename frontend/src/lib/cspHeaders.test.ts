import { describe, expect, it } from 'vitest';
import headers from '../../public/_headers?raw';

// O token de sessão fica no localStorage: a CSP bloqueante é a defesa contra XSS.
const csp = headers.match(/^\s*Content-Security-Policy: (.*)$/m)?.[1] ?? '';

describe('CSP do Cloudflare Pages', () => {
  it('está em modo bloqueante, não só relatório', () => {
    expect(csp).not.toBe('');
    expect(headers).not.toMatch(/^\s*Content-Security-Policy-Report-Only:/m);
  });

  it('não libera script inline nem eval, e trava objetos, base e iframes', () => {
    const script = csp.match(/script-src ([^;]*)/)?.[1] ?? '';
    expect(script).not.toContain("'unsafe-inline'");
    expect(script).not.toContain("'unsafe-eval'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("base-uri 'self'");
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it('libera o que o app usa: login Google, API no Cloud Run e Sentry', () => {
    expect(csp).toMatch(/script-src[^;]*https:\/\/accounts\.google\.com/);
    expect(csp).toMatch(/style-src[^;]*https:\/\/accounts\.google\.com/);
    expect(csp).toMatch(/frame-src[^;]*https:\/\/accounts\.google\.com/);
    expect(csp).toMatch(/connect-src[^;]*https:\/\/fiscwise-api-45ckqevl6a-rj\.a\.run\.app/);
    expect(csp).toMatch(/connect-src[^;]*ingest\.us\.sentry\.io/);
  });

  // SEC-B21: a API tem host exato (DEPLOY.md, cloudrun.env.yaml); o curinga
  // *.run.app liberava qualquer serviço de qualquer conta do Cloud Run.
  it('não libera qualquer serviço do Cloud Run', () => {
    expect(csp).not.toContain('*.run.app');
  });

  // PERF-04: as fontes são próprias (self-hosted); o login com Google roda
  // num iframe de accounts.google.com e não precisa do Google Fonts.
  it('não libera o Google Fonts', () => {
    expect(csp).not.toContain('fonts.googleapis.com');
    expect(csp).not.toContain('fonts.gstatic.com');
  });
});
