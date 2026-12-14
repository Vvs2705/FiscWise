/**
 * Link vindo de dado externo (mídia do WhatsApp, anexos): só https vira href.
 * `javascript:`, `data:`, `http:` e textos inválidos não viram link (SEC-B17).
 */
export function safeHref(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value.trim());
    return url.protocol === 'https:' ? url.href : undefined;
  } catch {
    return undefined;
  }
}
