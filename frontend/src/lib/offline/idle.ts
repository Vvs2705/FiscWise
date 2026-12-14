/**
 * Roda `fn` só depois do evento load e num momento ocioso do navegador
 * (PERF-02: o registro do service worker não disputa a primeira pintura).
 * Devolve a função que cancela o agendamento.
 */
export function depoisDoLoadEmOcio(fn: () => void, atrasoSemIdleMs = 1500): () => void {
  let cancelado = false;
  let idleId: number | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const w = window as Window & {
    requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
    cancelIdleCallback?: (id: number) => void;
  };

  const emOcio = () => {
    if (cancelado) return;
    const rodar = () => {
      if (!cancelado) fn();
    };
    if (typeof w.requestIdleCallback === 'function') {
      idleId = w.requestIdleCallback(rodar, { timeout: 5000 });
    } else {
      timer = setTimeout(rodar, atrasoSemIdleMs);
    }
  };

  const aoCarregar = () => emOcio();
  if (document.readyState === 'complete') emOcio();
  else w.addEventListener('load', aoCarregar, { once: true });

  return () => {
    cancelado = true;
    w.removeEventListener('load', aoCarregar);
    if (idleId !== undefined) w.cancelIdleCallback?.(idleId);
    if (timer !== undefined) clearTimeout(timer);
  };
}
