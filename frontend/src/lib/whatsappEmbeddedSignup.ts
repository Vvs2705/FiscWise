/**
 * Embedded Signup da Meta (WPP-02): cada escritório conecta o próprio número
 * de WhatsApp e cadastra o próprio cartão na Meta. O navegador só abre a janela
 * da Meta e repassa ao servidor o código (válido por 5 minutos) e os ids da
 * conta; a troca pelo token acontece no servidor (POST /whatsapp/conexao).
 *
 * Ligar em produção exige liberar na CSP (public/_headers) os endereços da
 * Meta: script-src https://connect.facebook.net e frame-src
 * https://www.facebook.com https://web.facebook.com (DEPLOY.md, seção "WhatsApp oficial da Meta").
 */

export interface SignupFinalizado {
  waba_id: string;
  phone_number_id: string;
  business_id?: string;
}

export type EventoSignup =
  | { tipo: 'finalizado'; dados: SignupFinalizado }
  | { tipo: 'cancelado'; etapa?: string }
  | { tipo: 'erro'; mensagem?: string };

const SO_DIGITOS = /^\d{5,30}$/;

/** Só aceita mensagens vindas de um domínio da Meta. */
export function origemDaMeta(origin: string): boolean {
  try {
    const host = new URL(origin).hostname;
    return new URL(origin).protocol === 'https:' && (host === 'facebook.com' || host.endsWith('.facebook.com'));
  } catch {
    return false;
  }
}

/**
 * Lê o evento WA_EMBEDDED_SIGNUP que a janela da Meta manda por postMessage.
 * Devolve null para qualquer outra mensagem (ou origem que não seja da Meta).
 */
export function lerEventoSignup(origin: string, data: unknown): EventoSignup | null {
  if (!origemDaMeta(origin)) return null;
  let obj: unknown = data;
  if (typeof data === 'string') {
    try {
      obj = JSON.parse(data);
    } catch {
      return null;
    }
  }
  if (!obj || typeof obj !== 'object') return null;
  const msg = obj as { type?: string; event?: string; data?: Record<string, unknown> };
  if (msg.type !== 'WA_EMBEDDED_SIGNUP') return null;
  const d = msg.data ?? {};
  if (msg.event === 'FINISH') {
    const waba = String(d.waba_id ?? '');
    const pnid = String(d.phone_number_id ?? '');
    if (!SO_DIGITOS.test(waba) || !SO_DIGITOS.test(pnid)) return { tipo: 'erro' };
    const business = d.business_id != null ? String(d.business_id) : undefined;
    return {
      tipo: 'finalizado',
      dados: {
        waba_id: waba,
        phone_number_id: pnid,
        ...(business && SO_DIGITOS.test(business) ? { business_id: business } : {}),
      },
    };
  }
  if (msg.event === 'CANCEL') {
    return { tipo: 'cancelado', etapa: typeof d.current_step === 'string' ? d.current_step : undefined };
  }
  if (msg.event === 'ERROR') {
    return { tipo: 'erro', mensagem: typeof d.error_message === 'string' ? d.error_message : undefined };
  }
  return null;
}

interface FacebookSdk {
  init(opts: { appId: string; autoLogAppEvents: boolean; xfbml: boolean; version: string }): void;
  login(
    cb: (resp: { authResponse?: { code?: string } | null; status?: string }) => void,
    opts: Record<string, unknown>
  ): void;
}

declare global {
  interface Window {
    FB?: FacebookSdk;
    fbAsyncInit?: () => void;
  }
}

const SDK_URL = 'https://connect.facebook.net/pt_BR/sdk.js';
let carregando: Promise<FacebookSdk> | null = null;

/** Carrega o SDK da Meta uma vez, só quando a pessoa clica em conectar. */
export function carregarSdkDaMeta(appId: string, versao: string): Promise<FacebookSdk> {
  if (window.FB) return Promise.resolve(window.FB);
  if (carregando) return carregando;
  carregando = new Promise<FacebookSdk>((resolve, reject) => {
    window.fbAsyncInit = () => {
      if (!window.FB) {
        reject(new Error('sdk'));
        return;
      }
      window.FB.init({ appId, autoLogAppEvents: true, xfbml: false, version: versao });
      resolve(window.FB);
    };
    const script = document.createElement('script');
    script.src = SDK_URL;
    script.async = true;
    script.defer = true;
    script.crossOrigin = 'anonymous';
    script.onerror = () => {
      carregando = null;
      reject(new Error('sdk'));
    };
    document.body.appendChild(script);
  });
  return carregando;
}

/** Opções do FB.login para o Embedded Signup (resposta em código, para o servidor). */
export function opcoesDoLogin(configId: string): Record<string, unknown> {
  return {
    config_id: configId,
    response_type: 'code',
    override_default_response_type: true,
    extras: { setup: {} },
  };
}
