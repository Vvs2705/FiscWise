import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { AlertTriangle, Mail, MailCheck } from 'lucide-react';
import { AuthPage, BackToLogin } from '@/features/auth/components/LoginShell';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { getApiErrorMessage } from '@/lib/api';
import { passwordResetAvailable, requestPasswordReset } from '@/lib/auth';

const schema = z.object({
  email: z.string().trim().email('E-mail inválido'),
});
type FormValues = z.infer<typeof schema>;

export function ForgotPasswordPage() {
  // null = ainda verificando (ou não deu para saber): não mostra aviso.
  const [available, setAvailable] = useState<boolean | null>(null);
  const [sentMessage, setSentMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const form = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: '' } });

  useEffect(() => {
    let active = true;
    passwordResetAvailable()
      .then((ok) => active && setAvailable(ok))
      .catch(() => active && setAvailable(null));
    return () => {
      active = false;
    };
  }, []);

  const onSubmit = async ({ email }: FormValues) => {
    setError(null);
    try {
      const { message } = await requestPasswordReset(email);
      setSentMessage(message);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Não foi possível enviar o pedido. Tente novamente.'));
    }
  };

  return (
    <AuthPage>
      <div className="animate-fade-in-up [animation-duration:200ms]">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">Esqueci minha senha</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Informe o e-mail da sua conta. Enviaremos um link para criar uma nova senha.
        </p>

        <div className="mt-8">
          {available === false && (
            <div
              role="alert"
              className="mb-5 flex gap-2.5 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
              <p>
                A recuperação de senha por e-mail está indisponível nesta instalação. Fale com o suporte
                para redefinir o seu acesso.
              </p>
            </div>
          )}

          {sentMessage ? (
            <div role="status" className="space-y-4">
              <div className="flex gap-2.5 rounded-lg border border-success/40 bg-success/10 p-3 text-sm">
                <MailCheck className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                <p>{sentMessage} Confira também a caixa de spam. O link vale por 1 hora.</p>
              </div>
              <Button variant="outline" className="w-full" onClick={() => setSentMessage(null)}>
                Enviar para outro e-mail
              </Button>
            </div>
          ) : (
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4" noValidate>
              <FormField label="E-mail" htmlFor="email" error={form.formState.errors.email?.message} required>
                <div className="relative">
                  <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                  <Input
                    id="email"
                    type="email"
                    autoComplete="email"
                    inputMode="email"
                    placeholder="voce@escritorio.com.br"
                    className="h-11 pl-9"
                    {...form.register('email')}
                  />
                </div>
              </FormField>

              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}

              <Button type="submit" size="lg" className="h-11 w-full" disabled={form.formState.isSubmitting}>
                {form.formState.isSubmitting ? 'Enviando...' : 'Enviar link de redefinição'}
              </Button>
            </form>
          )}
        </div>

        <BackToLogin />
      </div>
    </AuthPage>
  );
}
