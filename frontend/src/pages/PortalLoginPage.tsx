import { useState, useEffect, useCallback, useRef, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { Loader2, Mail, MailWarning } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { AuthPage } from '@/features/auth/components/LoginShell';
import { useAuthStore } from '@/stores/authStore';
import { api, getApiErrorMessage } from '@/lib/api';
import { useSelfRequestPortalLink } from '@/features/portal/api';
import { clearApiCacheIfTenantChanged } from '@/lib/offline/apiCache';

// ---------------------------------------------------------------------------
// Portal Login — verifica o link mágico da URL ou deixa o cliente pedir um novo
// ---------------------------------------------------------------------------

type Phase = 'verifying' | 'error' | 'request' | 'requested';

export function PortalLoginPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const login = useAuthStore((state) => state.setUser);

  const [phase, setPhase] = useState<Phase>('verifying');
  const [errorMessage, setErrorMessage] = useState('');
  const [email, setEmail] = useState('');
  const [requestedMessage, setRequestedMessage] = useState('');
  const selfRequest = useSelfRequestPortalLink();
  // O token é de uso único: nunca verificar o mesmo duas vezes (StrictMode, re-render).
  const verifiedToken = useRef<string | null>(null);

  const verifyToken = useCallback(
    async (token: string) => {
      try {
        const res = await api.post('/api/v1/portal/magic-link/verify', { token });
        const { access_token, tenant_id, email: userEmail } = res.data;

        await clearApiCacheIfTenantChanged(tenant_id);
        localStorage.setItem('access_token', access_token);
        localStorage.setItem('tenant_id', tenant_id);
        const portalUser = { id: '', email: userEmail, full_name: '', phone: undefined, role: 'client' };
        localStorage.setItem('user', JSON.stringify(portalUser));
        login(portalUser);

        // PRT-03: entra direto, sem tela intermediária.
        navigate('/portal/dashboard', { replace: true });
      } catch (err: unknown) {
        setPhase('error');
        setErrorMessage(
          getApiErrorMessage(err, 'Não foi possível verificar o link.')
        );
      }
    },
    [login, navigate]
  );

  useEffect(() => {
    const token = searchParams.get('token');
    if (!token) {
      setPhase(current => (current === 'requested' ? current : 'request'));
      return;
    }
    if (verifiedToken.current === token) return;
    verifiedToken.current = token;
    setPhase('verifying');
    void verifyToken(token);
  }, [searchParams, verifyToken]);

  const askNewLink = () => {
    setErrorMessage('');
    setPhase('request');
    // Tira o token usado da URL para não ser verificado de novo.
    navigate('/portal/login', { replace: true });
  };

  const submitRequest = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = email.trim();
    if (!trimmed) return;
    try {
      const res = await selfRequest.mutateAsync(trimmed);
      setRequestedMessage(res.message);
      setPhase('requested');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível pedir o link agora. Tente mais tarde.'));
    }
  };

  const H1 = 'text-2xl font-semibold tracking-tight text-foreground sm:text-3xl';

  return (
    <AuthPage>
      <div className="animate-fade-in-up [animation-duration:200ms]" aria-live="polite">
        <p className="text-sm font-medium text-primary">Portal do cliente</p>

        {phase === 'verifying' && (
          <div role="status" className="mt-1">
            <h1 className={H1}>Verificando seu link</h1>
            <p className="mt-2 flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-primary" aria-hidden="true" />
              Só um instante.
            </p>
          </div>
        )}

        {phase === 'request' && (
          <>
            <h1 className={`mt-1 ${H1}`}>Receba seu link de acesso</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              Informe o e-mail cadastrado no seu escritório contábil. O link vale por 24 horas.
            </p>
            <form onSubmit={e => void submitRequest(e)} className="mt-8 space-y-4" noValidate>
              <FormField label="E-mail" htmlFor="portal-email" required>
                <Input
                  id="portal-email"
                  name="email"
                  type="email"
                  required
                  autoComplete="email"
                  inputMode="email"
                  value={email}
                  onChange={e => setEmail(e.target.value)}
                  placeholder="voce@empresa.com.br"
                  className="h-11"
                />
              </FormField>
              <Button type="submit" size="lg" className="h-11 w-full" disabled={selfRequest.isPending}>
                {selfRequest.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Mail className="h-4 w-4" aria-hidden="true" />
                )}
                Enviar link de acesso
              </Button>
            </form>
          </>
        )}

        {phase === 'requested' && (
          <div role="status">
            <h1 className={`mt-1 ${H1}`}>Verifique seu e-mail</h1>
            <p className="mt-2 text-sm text-muted-foreground">{requestedMessage}</p>
            <p className="mt-3 text-sm text-muted-foreground">
              Não chegou? Confira a caixa de spam ou peça ao seu escritório para confirmar o seu
              e-mail cadastrado.
            </p>
            <Button variant="outline" className="mt-6 w-full" onClick={() => setPhase('request')}>
              Usar outro e-mail
            </Button>
          </div>
        )}

        {phase === 'error' && (
          <div>
            <span className="mt-4 flex h-11 w-11 items-center justify-center rounded-lg border border-destructive/25 bg-destructive/10 text-destructive">
              <MailWarning className="h-5 w-5" aria-hidden="true" />
            </span>
            <h1 className={`mt-6 ${H1}`}>Link inválido ou expirado</h1>
            <p role="alert" className="mt-2 text-sm text-muted-foreground">{errorMessage}</p>
            <Button size="lg" className="mt-8 h-11 w-full" onClick={askNewLink}>
              Pedir novo link
            </Button>
          </div>
        )}

        <p className="mt-8 border-t border-border pt-5 text-xs text-muted-foreground">
          Acesso por link enviado ao seu e-mail, de uso único.
        </p>
      </div>
    </AuthPage>
  );
}

export default PortalLoginPage;
