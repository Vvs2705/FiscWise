import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CheckCircle2, Loader2, MailWarning } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { cn } from '@/lib/utils';
import { AuthPage } from '@/features/auth/components/LoginShell';
import { api, getApiErrorMessage } from '@/lib/api';
import { useAuthStore } from '@/stores/authStore';

/*
 * /confirmar-email?token=... — destino do link enviado no cadastro (SEC-M5).
 * O token vai para POST /auth/verify-email, que é público e idempotente:
 * abrir o link duas vezes não dá erro. Se o link venceu (3 dias) e a pessoa
 * está logada, ela pede outro aqui mesmo.
 */

type Phase = 'verifying' | 'done' | 'error' | 'missing';

/* Link com cara de botão (mesmas classes do Button). */
const LINK_BUTTON =
  'inline-flex h-11 items-center justify-center gap-2 rounded-md px-5 text-base font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background';
const LINK_PRIMARY = cn(LINK_BUTTON, 'bg-primary text-primary-foreground shadow-sm hover:bg-primary/90');
const LINK_GHOST = cn(LINK_BUTTON, 'h-10 text-sm text-foreground hover:bg-muted');

const H1 = 'text-2xl font-semibold tracking-tight text-foreground sm:text-3xl';
const INVALID_FALLBACK = 'Link de confirmação inválido ou expirado. Peça um novo na sua conta.';

export function ConfirmEmailPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated && !!s.user);
  const [phase, setPhase] = useState<Phase>(token ? 'verifying' : 'missing');
  const [error, setError] = useState('');
  const [resend, setResend] = useState<{ state: 'idle' | 'sending' | 'sent' | 'failed'; message?: string }>({
    state: 'idle',
  });
  // Uma verificação por token (StrictMode monta o efeito duas vezes).
  const checked = useRef<string | null>(null);

  useEffect(() => {
    if (!token || checked.current === token) return;
    checked.current = token;
    setPhase('verifying');
    api
      .post('/api/v1/auth/verify-email', { token })
      .then(() => setPhase('done'))
      .catch((err: unknown) => {
        setError(getApiErrorMessage(err, INVALID_FALLBACK));
        setPhase('error');
      });
  }, [token]);

  const askNewLink = async () => {
    setResend({ state: 'sending' });
    try {
      const { data } = await api.post<{ message?: string }>('/api/v1/auth/verify-email/resend');
      setResend({ state: 'sent', message: data?.message ?? 'Enviamos um novo link para o seu e-mail.' });
    } catch (err) {
      setResend({
        state: 'failed',
        message: getApiErrorMessage(err, 'Não foi possível enviar um novo link agora. Tente mais tarde.'),
      });
    }
  };

  const continueLink = isAuthenticated ? '/painel' : '/login';
  const continueLabel = isAuthenticated ? 'Ir para o painel' : 'Entrar no FiscWise';

  return (
    <AuthPage>
      <div className="animate-fade-in-up [animation-duration:200ms]" aria-live="polite">
        {phase === 'verifying' && (
          <div role="status" className="flex items-start gap-3">
            <Loader2 className="mt-1 h-5 w-5 shrink-0 animate-spin text-primary" aria-hidden="true" />
            <div>
              <h1 className={H1}>Confirmando seu e-mail</h1>
              <p className="mt-2 text-sm text-muted-foreground">Só um instante.</p>
            </div>
          </div>
        )}

        {phase === 'done' && (
          <div>
            <span className="flex h-11 w-11 items-center justify-center rounded-lg border border-success/25 bg-success/10 text-success">
              <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
            </span>
            <h1 className={`mt-6 ${H1}`}>E-mail confirmado</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              Pronto. A partir de agora os avisos da sua conta chegam neste endereço.
            </p>
            <Link to={continueLink} className={cn(LINK_PRIMARY, 'mt-8 w-full')}>{continueLabel}</Link>
          </div>
        )}

        {(phase === 'error' || phase === 'missing') && (
          <div>
            <span className="flex h-11 w-11 items-center justify-center rounded-lg border border-destructive/25 bg-destructive/10 text-destructive">
              <MailWarning className="h-5 w-5" aria-hidden="true" />
            </span>
            <h1 className={`mt-6 ${H1}`}>Não deu para confirmar</h1>
            <p role="alert" className="mt-2 text-sm text-muted-foreground">
              {phase === 'missing'
                ? 'Este link está incompleto. Abra de novo o link do e-mail ou peça um novo.'
                : error}
            </p>

            {isAuthenticated ? (
              <div className="mt-8 space-y-3">
                <Button
                  type="button"
                  size="lg"
                  className="h-11 w-full"
                  onClick={() => void askNewLink()}
                  disabled={resend.state === 'sending' || resend.state === 'sent'}
                >
                  {resend.state === 'sending' ? 'Enviando...' : 'Enviar um novo link'}
                </Button>
                {resend.message && (
                  <p
                    role={resend.state === 'failed' ? 'alert' : 'status'}
                    className={resend.state === 'failed' ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}
                  >
                    {resend.message}
                  </p>
                )}
                <Link to="/painel" className={cn(LINK_GHOST, 'w-full')}>Ir para o painel</Link>
              </div>
            ) : (
              <div className="mt-8 space-y-3">
                <p className="text-sm text-muted-foreground">
                  Entre na sua conta para pedir um novo link de confirmação.
                </p>
                <Link to="/login?next=%2Fconfirmar-email" className={cn(LINK_PRIMARY, 'w-full')}>Entrar no FiscWise</Link>
              </div>
            )}
          </div>
        )}
      </div>
    </AuthPage>
  );
}

export default ConfirmEmailPage;
