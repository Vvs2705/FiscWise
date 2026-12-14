import { describe, expect, it } from 'vitest';
import { safeHref } from './safeHref';

describe('safeHref', () => {
  it('aceita https', () => {
    expect(safeHref('https://exemplo.com.br/arquivo.pdf')).toBe('https://exemplo.com.br/arquivo.pdf');
  });

  it.each([
    'javascript:alert(1)',
    ' JavaScript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'http://exemplo.com.br/a.pdf',
    '/relativo/a.pdf',
    'não é url',
    '',
    null,
    undefined,
  ])('recusa %s', (value) => {
    expect(safeHref(value)).toBeUndefined();
  });
});
