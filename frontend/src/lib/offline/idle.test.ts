import { afterEach, describe, expect, it, vi } from 'vitest';
import { depoisDoLoadEmOcio } from './idle';

describe('depoisDoLoadEmOcio (PERF-02)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('espera o load e o ócio antes de rodar', () => {
    const listeners: Record<string, () => void> = {};
    const idle: Array<() => void> = [];
    vi.stubGlobal('document', { readyState: 'loading' });
    vi.stubGlobal('window', {
      addEventListener: (ev: string, fn: () => void) => (listeners[ev] = fn),
      removeEventListener: vi.fn(),
      requestIdleCallback: (fn: () => void) => (idle.push(fn), 1),
      cancelIdleCallback: vi.fn(),
    });
    const fn = vi.fn();
    depoisDoLoadEmOcio(fn);
    expect(fn).not.toHaveBeenCalled();
    listeners.load();
    expect(fn).not.toHaveBeenCalled();
    idle[0]();
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('sem requestIdleCallback usa um atraso e pode ser cancelado', () => {
    vi.useFakeTimers();
    vi.stubGlobal('document', { readyState: 'complete' });
    vi.stubGlobal('window', { addEventListener: vi.fn(), removeEventListener: vi.fn() });
    const fn = vi.fn();
    const cancelar = depoisDoLoadEmOcio(fn);
    cancelar();
    vi.runAllTimers();
    expect(fn).not.toHaveBeenCalled();

    depoisDoLoadEmOcio(fn);
    vi.runAllTimers();
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
