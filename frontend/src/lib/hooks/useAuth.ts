import { useAuthStore } from '@/stores/authStore';
import {
  login as authLogin,
  register as authRegister,
  loginWithGoogle as authLoginWithGoogle,
  verify2FA as authVerify2FA,
  registerWithGoogle as authRegisterWithGoogle,
  isMfaChallenge,
  isGoogleSignupRequired,
  isPasswordExpired,
  passwordExpiredPath,
  saveGoogleSignup,
  type GoogleRegisterData,
  type LoginCredentials,
  type RegisterData,
  type MfaChallenge,
} from '@/lib/auth';
import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import axios from 'axios';
import { getApiErrorMessage } from '@/lib/api';
import { OFFICE_HOME } from '@/features/portal/access';

// PERF-01: o sonner (~10 kB) fica fora do caminho crítico do /login e do
// /register; só baixa quando um aviso precisa aparecer.
function avisar(tipo: 'error' | 'success' | 'info' | 'warning', mensagem: string) {
  void import('sonner').then(({ toast }) => toast[tipo](mensagem));
}

/**
 * Resolve a user-friendly auth error message while distinguishing failure
 * classes so the user gets actionable feedback instead of a silent dead-end
 * (see CORRECOES.md C2):
 *   - network / CORS failure (no HTTP response reached the browser)
 *   - 5xx server error
 *   - 401 invalid credentials
 *   - other API errors (uses the `detail` returned by the backend)
 *
 * The real error is always logged so it shows up in the browser console and
 * any monitoring (Sentry) for diagnosis.
 */
export function getAuthErrorMessage(error: unknown, fallback: string): string {
  // Always log the underlying error for diagnostics.
  console.error('[auth] login failed:', error);

  if (axios.isAxiosError(error)) {
    // No response → request never completed (network down, CORS, DNS, timeout).
    if (!error.response) {
      return 'Não foi possível entrar. Verifique sua conexão e tente novamente.';
    }

    const status = error.response.status;

    if (status === 401) {
      // Prefer the backend message when present, fall back to a clear default.
      return getApiErrorMessage(error, 'E-mail ou senha incorretos.');
    }

    if (status === 429) {
      return getApiErrorMessage(error, 'Muitas tentativas. Aguarde alguns minutos e tente de novo.');
    }

    if (status >= 500) {
      return 'Nossos servidores estão instáveis no momento. Tente novamente em instantes.';
    }

    return getApiErrorMessage(error, fallback);
  }

  return fallback;
}

/**
 * Destino depois de entrar (LOG-04): a página pedida antes do login (?next=,
 * só caminho interno do app) ou, vindo do botão "Assinar" da página inicial
 * (?plano=slug), a contratação daquele plano. Sem nada, o painel.
 */
export function destinoAposEntrar(search: string): string {
  const params = new URLSearchParams(search);
  const next = params.get('next');
  if (next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/\\')) {
    return next;
  }
  const plano = params.get('plano');
  return plano && /^[a-z0-9_-]{1,40}$/.test(plano)
    ? `/assinatura?plano=${encodeURIComponent(plano)}`
    : OFFICE_HOME;
}

export function useAuth() {
  const { user, isAuthenticated, setUser, logout, checkAuth } = useAuthStore();
  const [isLoading, setIsLoading] = useState(false);
  /** Mensagem do último erro de login/2FA, mostrada no formulário (LOG-03). */
  const [authError, setAuthError] = useState<string | null>(null);
  /**
   * When the server requires 2FA, we store the challenge here so the
   * LoginPage can render the OTP input screen.
   */
  const [mfaChallenge, setMfaChallenge] = useState<MfaChallenge | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const irAposEntrar = () => navigate(destinoAposEntrar(location.search), { replace: true });

  // Login: o erro aparece no próprio formulário (sem toast duplicado) e o
  // sucesso não precisa de aviso: a tela muda.
  const login = async (credentials: LoginCredentials) => {
    setIsLoading(true);
    setAuthError(null);
    try {
      const result = await authLogin(credentials);
      if (isPasswordExpired(result)) {
        navigate(passwordExpiredPath(result));
        return;
      }
      if (isMfaChallenge(result)) {
        // A tela de 2 etapas mostra a mensagem do desafio.
        setMfaChallenge(result);
        return; // Do NOT navigate yet
      }
      setUser(result.user);
      setMfaChallenge(null);
      irAposEntrar();
    } catch (error: unknown) {
      setAuthError(getAuthErrorMessage(error, 'Não foi possível entrar. Tente novamente.'));
      throw error;
    } finally {
      setIsLoading(false);
    }
  };

  const register = async (data: RegisterData) => {
    setIsLoading(true);
    try {
      const response = await authRegister(data);
      setUser(response.user);
      irAposEntrar();
    } catch (error: unknown) {
      const message = getAuthErrorMessage(error, 'Erro ao criar conta');
      avisar('error', message);
      throw error;
    } finally {
      setIsLoading(false);
    }
  };

  const loginWithGoogle = async (credential: string) => {
    setIsLoading(true);
    setAuthError(null);
    try {
      const result = await authLoginWithGoogle(credential);
      if (isPasswordExpired(result)) {
        navigate(passwordExpiredPath(result));
        return;
      }
      if (isMfaChallenge(result)) {
        setMfaChallenge(result);
        return;
      }
      if (isGoogleSignupRequired(result)) {
        // E-mail sem conta: nada foi criado. Leva para o cadastro do escritório
        // (termos + plano) — mantém o ?plano= vindo da página inicial.
        saveGoogleSignup(result);
        const params = new URLSearchParams(location.search);
        params.set('google', '1');
        navigate(`/register?${params.toString()}`);
        return result;
      }
      setUser(result.user);
      setMfaChallenge(null);
      irAposEntrar();
    } catch (error: unknown) {
      setAuthError(
        getAuthErrorMessage(error, 'Não foi possível entrar com o Google. Tente de novo ou use e-mail e senha.'),
      );
      return undefined;
    } finally {
      setIsLoading(false);
    }
  };

  /** O botão do Google falhou antes de chegar ao servidor (popup fechado, bloqueado). */
  const reportGoogleError = () =>
    setAuthError('Não foi possível entrar com o Google. Tente de novo ou use e-mail e senha.');

  const registerWithGoogle = async (data: GoogleRegisterData) => {
    setIsLoading(true);
    try {
      const response = await authRegisterWithGoogle(data);
      setUser(response.user);
      irAposEntrar();
    } catch (error: unknown) {
      const message = getAuthErrorMessage(error, 'Erro ao criar conta');
      avisar('error', message);
      throw error;
    } finally {
      setIsLoading(false);
    }
  };

  /** Called after the user enters the OTP code on the 2FA screen */
  const verify2FA = async (otpCode: string) => {
    if (!mfaChallenge) return;
    setIsLoading(true);
    setAuthError(null);
    try {
      const response = await authVerify2FA(mfaChallenge.mfa_token, otpCode);
      if (isPasswordExpired(response)) {
        setMfaChallenge(null);
        navigate(passwordExpiredPath(response));
        return;
      }
      setUser(response.user);
      setMfaChallenge(null);
      irAposEntrar();
    } catch (error: unknown) {
      setAuthError(getAuthErrorMessage(error, 'Código inválido ou expirado. Tente novamente.'));
      throw error;
    } finally {
      setIsLoading(false);
    }
  };

  /** Cancel the 2FA challenge and go back to the login form */
  const cancelMfa = () => {
    setMfaChallenge(null);
    setAuthError(null);
  };

  return {
    user,
    isAuthenticated,
    isLoading,
    mfaChallenge,
    authError,
    reportGoogleError,
    login,
    register,
    registerWithGoogle,
    loginWithGoogle,
    verify2FA,
    cancelMfa,
    logout,
    checkAuth,
  };
}
