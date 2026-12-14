/**
 * Depois de um deploy novo, a aba aberta ainda aponta para chunks que não
 * existem mais e a troca de tela falha. O Vite avisa com `vite:preloadError`:
 * recarregamos uma única vez (o HTML novo traz os chunks novos). Se falhar de
 * novo logo em seguida, não recarrega em laço: o ErrorBoundary mostra a tela
 * de erro com "Recarregar".
 */
const KEY = 'fw-preload-reload-at';
const WINDOW_MS = 30_000;

export function shouldReloadAfterPreloadError(
  storage: Pick<Storage, 'getItem' | 'setItem'>,
  now: number = Date.now(),
): boolean {
  const last = Number(storage.getItem(KEY) ?? 0);
  if (last && now - last < WINDOW_MS) return false;
  storage.setItem(KEY, String(now));
  return true;
}

export function installPreloadRecovery(win: Window = window): void {
  win.addEventListener('vite:preloadError', (event) => {
    let reload: boolean;
    try {
      reload = shouldReloadAfterPreloadError(win.sessionStorage);
    } catch {
      reload = false;
    }
    if (!reload) return;
    event.preventDefault();
    win.location.reload();
  });
}
