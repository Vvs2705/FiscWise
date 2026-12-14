import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { Lock } from 'lucide-react';
import { AuthPage, BackToLogin } from '@/features/auth/components/LoginShell';
import { PasswordToggle } from '@/features/auth/components/PasswordToggle';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { getApiErrorMessage } from '@/lib/api';
import { confirmPasswordReset, newPasswordError } from '@/lib/auth';

const schema = z
  .object({
    new_password: z.string(),
    confirm_password: z.string().min(1, 'Confirme a senha'),
  })
  .superRefine((d, ctx) => {
    const problem = newPasswordError(d.new_password);
    if (problem) ctx.addIssue({ code: z.ZodIssueCode.custom, message: problem, path: ['new_password'] });
    if (d.new_password !== d.confirm_password) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: 'As senhas não coincidem', path: ['confirm_password'] });
    }
  });
type FormValues = z.infer<typeof schema>;

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const expirada = params.get('expirada') === '1';
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { new_password: '', confirm_password: '' },
  });

  const onSubmit = async ({ new_password }: FormValues) => {
    setError(null);
    try {
      await confirmPasswordReset(token, new_password);
      toast.success('Senha redefinida. Entre com a nova senha.');
      navigate('/login', { replace: true });
    } catch (err) {
      setError(getApiErrorMessage(err, 'Não foi possível redefinir a senha. Solicite um novo link.'));
    }
  };

  return (
    <AuthPage>
      <div className="animate-fade-in-up [animation-duration:200ms]">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
          {expirada ? 'Sua senha expirou' : 'Criar nova senha'}
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {expirada
            ? 'Para continuar, crie uma senha nova, diferente da atual. Depois é só entrar com ela.'
            : 'Ao salvar, todas as sessões abertas da sua conta serão encerradas.'}
        </p>

        <div className="mt-8">
          {!token ? (
            <div role="alert" className="space-y-4 text-sm">
              <p>Este link de redefinição está incompleto. Solicite um novo link pelo e-mail da sua conta.</p>
              <Link to="/esqueci-senha" className="font-medium text-primary underline-offset-4 hover:underline">
                Solicitar novo link
              </Link>
            </div>
          ) : (
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4" noValidate>
              <FormField
                label="Nova senha"
                htmlFor="new_password"
                error={form.formState.errors.new_password?.message}
                required
              >
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                  <Input
                    id="new_password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    placeholder="Mínimo de 8 caracteres"
                    className="h-11 pl-9 pr-11"
                    {...form.register('new_password')}
                  />
                  <PasswordToggle
                    shown={showPassword}
                    onToggle={() => setShowPassword((v) => !v)}
                    controls="new_password confirm_password"
                  />
                </div>
              </FormField>

              <FormField
                label="Confirmar nova senha"
                htmlFor="confirm_password"
                error={form.formState.errors.confirm_password?.message}
                required
              >
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                  <Input
                    id="confirm_password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    placeholder="Repita a senha"
                    className="h-11 pl-9"
                    {...form.register('confirm_password')}
                  />
                </div>
              </FormField>

              {error && (
                <div role="alert" className="space-y-1 text-sm text-destructive">
                  <p>{error}</p>
                  <Link to="/esqueci-senha" className="font-medium text-primary underline-offset-4 hover:underline">
                    Solicitar novo link
                  </Link>
                </div>
              )}

              <Button type="submit" size="lg" className="h-11 w-full" disabled={form.formState.isSubmitting}>
                {form.formState.isSubmitting ? 'Salvando...' : 'Salvar nova senha'}
              </Button>
            </form>
          )}
        </div>

        <BackToLogin />
      </div>
    </AuthPage>
  );
}
