import { useEffect, useState, type ChangeEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Building2 } from 'lucide-react';
import { AuthPage } from '@/features/auth/components/LoginShell';
import { TermsConsent, TERMS_REQUIRED_MESSAGE } from '@/features/auth/components/TermsConsent';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { api, getApiErrorMessage } from '@/lib/api';
import axios from 'axios';
import {
  completeSignup,
  documentoValido,
  fetchTenant,
  formatarDocumento,
  mensagemErroDocumento,
  somenteDigitos,
} from '@/lib/auth';
import { useAuthStore } from '@/stores/authStore';

const schema = z.object({
  company_name: z.string().min(2, 'Nome deve ter ao menos 2 caracteres'),
  // Obrigatório: um teste grátis por CNPJ/CPF (backend valida de novo).
  document: z
    .string()
    .min(1, 'Informe o CNPJ ou CPF')
    .refine(documentoValido, 'CNPJ ou CPF inválido. Confira os números.'),
});
type FormValues = z.infer<typeof schema>;

/**
 * Escritório sem cadastro concluído (p.ex. criado pelo antigo login Google
 * automático): o servidor recusa todo o sistema com 403 SIGNUP_INCOMPLETE até
 * o responsável informar o escritório e aceitar os Termos. A conta começa
 * com 14 dias de teste grátis do Premium (backend: onboarding.complete-signup).
 */
export function CompleteSignupPage() {
  const navigate = useNavigate();
  const { user, isAuthenticated, updateUser, logout } = useAuthStore();
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [termsError, setTermsError] = useState('');
  const [saving, setSaving] = useState(false);
  const isOwner = user?.role === 'owner';

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { company_name: '', document: '' },
  });

  useEffect(() => {
    if (!isAuthenticated) {
      navigate('/login', { replace: true });
      return;
    }
    // Já concluído (ou concluído em outra aba): segue para o sistema.
    void api
      .get<{ signup_complete?: boolean }>('/api/v1/auth/me')
      .then(({ data }) => {
        if (data.signup_complete !== false) {
          updateUser({ signup_complete: true });
          navigate('/painel', { replace: true });
        }
      })
      .catch(() => undefined);
    void fetchTenant()
      .then((t) => form.reset({ company_name: t.name ?? '', document: formatarDocumento(t.document ?? '') }))
      .catch(() => undefined);
  }, [isAuthenticated, navigate, updateUser, form]);

  const onSubmit = async (values: FormValues) => {
    if (!termsAccepted) {
      setTermsError(TERMS_REQUIRED_MESSAGE);
      return;
    }
    setTermsError('');
    setError(null);
    setSaving(true);
    try {
      await completeSignup({
        company_name: values.company_name,
        document: somenteDigitos(values.document),
        terms_accepted: true,
      });
      updateUser({ signup_complete: true });
      navigate('/painel', { replace: true });
    } catch (err) {
      const erroDocumento = axios.isAxiosError(err)
        ? mensagemErroDocumento(String(err.response?.headers?.['x-error-code'] ?? ''))
        : null;
      if (erroDocumento) {
        form.setError('document', { type: 'server', message: erroDocumento });
        return;
      }
      setError(getApiErrorMessage(err, 'Não foi possível concluir o cadastro. Tente novamente.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <AuthPage>
      <div className="animate-fade-in-up [animation-duration:200ms]">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">Concluir cadastro</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Antes de usar o FiscWise, informe o seu escritório e aceite os Termos de Uso. A conta
          começa com 14 dias de teste grátis do Premium, sem cartão; depois, assine o plano que
          preferir.
        </p>

        <div className="mt-8">
          {!isOwner ? (
            <div role="alert" className="space-y-4 text-sm">
              <p>
                O cadastro deste escritório ainda não foi concluído. Peça ao responsável pela conta
                para entrar e concluir o cadastro.
              </p>
              <Button type="button" variant="outline" className="w-full" onClick={() => logout('/login')}>
                Sair
              </Button>
            </div>
          ) : (
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4" noValidate>
              <FormField
                label="Nome do escritório / empresa"
                htmlFor="company_name"
                error={form.formState.errors.company_name?.message}
                required
              >
                <div className="relative">
                  <Building2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                  <Input
                    id="company_name"
                    autoComplete="organization"
                    className="pl-9"
                    placeholder="Seu nome profissional ou marca contábil"
                    {...form.register('company_name')}
                  />
                </div>
              </FormField>

              <FormField
                label="CNPJ / CPF"
                htmlFor="document"
                error={form.formState.errors.document?.message}
                hint="O teste grátis vale uma vez por CNPJ ou CPF."
                required
              >
                <Input
                  id="document"
                  inputMode="numeric"
                  autoComplete="off"
                  placeholder="00.000.000/0000-00 ou 000.000.000-00"
                  {...form.register('document', {
                    onChange: (e: ChangeEvent<HTMLInputElement>) =>
                      form.setValue('document', formatarDocumento(e.target.value)),
                  })}
                />
              </FormField>

              <TermsConsent
                checked={termsAccepted}
                onChange={(checked) => {
                  setTermsAccepted(checked);
                  if (checked) setTermsError('');
                }}
                error={termsError}
              />

              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}

              <Button type="submit" size="lg" className="h-11 w-full" disabled={saving}>
                {saving ? 'Salvando...' : 'Concluir cadastro'}
              </Button>
              <Button type="button" variant="ghost" className="w-full" onClick={() => logout('/login')}>
                Sair
              </Button>
            </form>
          )}
        </div>
      </div>
    </AuthPage>
  );
}
