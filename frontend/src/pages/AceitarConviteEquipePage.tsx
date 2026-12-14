import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { ArrowLeft, Eye, EyeOff, Lock, User } from 'lucide-react';
import { Logo } from '@/components/Logo';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { SkeletonList } from '@/components/ui/LoadingSkeleton';
import { getApiErrorMessage } from '@/lib/api';
import { newPasswordError } from '@/lib/auth';
import { aceitarConvite, consultarConvite, type ConsultaConvite } from '@/lib/hooks/useEquipe';

const schema = z
  .object({
    full_name: z.string().trim().min(2, 'Informe o seu nome'),
    password: z.string(),
    confirm_password: z.string().min(1, 'Confirme a senha'),
  })
  .superRefine((d, ctx) => {
    const problem = newPasswordError(d.password);
    if (problem) ctx.addIssue({ code: z.ZodIssueCode.custom, message: problem, path: ['password'] });
    if (d.password !== d.confirm_password) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: 'As senhas não coincidem', path: ['confirm_password'] });
    }
  });
type FormValues = z.infer<typeof schema>;

/** Link do convite da equipe (Lote N5): a pessoa escolhe nome e senha e entra no escritório. */
export function AceitarConviteEquipePage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const navigate = useNavigate();
  const [convite, setConvite] = useState<ConsultaConvite | null>(null);
  const [carregando, setCarregando] = useState(Boolean(token));
  const [erro, setErro] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { full_name: '', password: '', confirm_password: '' },
  });

  useEffect(() => {
    if (!token) return;
    let vivo = true;
    consultarConvite(token)
      .then((c) => {
        if (!vivo) return;
        setConvite(c);
        if (c.full_name) form.setValue('full_name', c.full_name);
      })
      .catch((err) => vivo && setErro(getApiErrorMessage(err, 'Convite inválido ou expirado.')))
      .finally(() => vivo && setCarregando(false));
    return () => {
      vivo = false;
    };
  }, [token, form]);

  const onSubmit = async ({ full_name, password }: FormValues) => {
    setErro(null);
    try {
      await aceitarConvite(token, full_name.trim(), password);
      toast.success('Convite aceito. Entre com o seu e-mail e a senha nova.');
      navigate('/login', { replace: true });
    } catch (err) {
      setErro(getApiErrorMessage(err, 'Não foi possível aceitar o convite.'));
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted px-4 py-10 text-foreground">
      <div className="w-full max-w-[440px] space-y-6">
        <div className="flex justify-center">
          <Logo variant="full" theme="auto" size={32} />
        </div>

        <div className="rounded-lg border border-border bg-card p-6 text-card-foreground shadow-md sm:p-8">
          <div className="mb-6 space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-[-0.02em]">Entrar na equipe</h1>
            {convite && (
              <p className="text-sm text-muted-foreground">
                Convite do escritório <strong className="text-foreground">{convite.escritorio}</strong> para{' '}
                <strong className="text-foreground">{convite.email}</strong>, como {convite.papel}. Escolha o seu
                nome e uma senha.
              </p>
            )}
          </div>

          {!token ? (
            <p role="alert" className="text-sm">
              Este link de convite está incompleto. Peça ao escritório para reenviar o convite.
            </p>
          ) : carregando ? (
            <SkeletonList count={2} />
          ) : !convite ? (
            <p role="alert" className="text-sm text-destructive">
              {erro ?? 'Convite inválido ou expirado. Peça ao escritório para reenviar o convite.'}
            </p>
          ) : (
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4" noValidate>
              <FormField label="Seu nome" htmlFor="full_name" error={form.formState.errors.full_name?.message} required>
                <div className="relative">
                  <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="full_name"
                    autoComplete="name"
                    className="pl-9"
                    aria-invalid={form.formState.errors.full_name ? true : undefined}
                    aria-describedby={form.formState.errors.full_name ? 'full_name-error' : undefined}
                    {...form.register('full_name')}
                  />
                </div>
              </FormField>

              <FormField label="Senha" htmlFor="password" error={form.formState.errors.password?.message} required>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    placeholder="Mínimo de 8 caracteres"
                    className="pl-9 pr-10"
                    aria-invalid={form.formState.errors.password ? true : undefined}
                    aria-describedby={form.formState.errors.password ? 'password-error' : undefined}
                    {...form.register('password')}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                    aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
                  </button>
                </div>
              </FormField>

              <FormField
                label="Confirmar senha"
                htmlFor="confirm_password"
                error={form.formState.errors.confirm_password?.message}
                required
              >
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="confirm_password"
                    type="password"
                    autoComplete="new-password"
                    placeholder="Repita a senha"
                    className="pl-9"
                    aria-invalid={form.formState.errors.confirm_password ? true : undefined}
                    aria-describedby={form.formState.errors.confirm_password ? 'confirm_password-error' : undefined}
                    {...form.register('confirm_password')}
                  />
                </div>
              </FormField>

              {erro && (
                <p role="alert" className="text-sm text-destructive">
                  {erro}
                </p>
              )}

              <Button type="submit" className="w-full" loading={form.formState.isSubmitting}>
                Aceitar convite
              </Button>
            </form>
          )}
        </div>

        <Link
          to="/login"
          className="mx-auto flex w-fit items-center gap-1.5 text-sm font-medium text-primary hover:text-primary/80"
        >
          <ArrowLeft className="h-4 w-4" />
          Ir para o login
        </Link>
      </div>
    </div>
  );
}
