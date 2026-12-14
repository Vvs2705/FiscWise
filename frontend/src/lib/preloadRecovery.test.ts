import { describe, expect, it } from 'vitest';
import { shouldReloadAfterPreloadError } from './preloadRecovery';

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
}

describe('shouldReloadAfterPreloadError', () => {
  it('recarrega na primeira falha', () => {
    expect(shouldReloadAfterPreloadError(memoryStorage(), 1_000_000)).toBe(true);
  });

  it('não recarrega de novo logo em seguida (sem laço)', () => {
    const s = memoryStorage();
    expect(shouldReloadAfterPreloadError(s, 1_000_000)).toBe(true);
    expect(shouldReloadAfterPreloadError(s, 1_010_000)).toBe(false);
  });

  it('volta a recarregar numa falha bem depois', () => {
    const s = memoryStorage();
    shouldReloadAfterPreloadError(s, 1_000_000);
    expect(shouldReloadAfterPreloadError(s, 1_000_000 + 60_000)).toBe(true);
  });
});
