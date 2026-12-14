/**
 * NotFoundPage — 404 personalizada (rota inexistente).
 * O noindex é aplicado por RouteTitle para qualquer rota fora da lista pública.
 */
import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Logo } from '@/components/Logo';
import { useAuthStore } from '@/stores/authStore';

export function NotFoundPage() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  useEffect(() => {
    document.title = 'Página não encontrada · FiscWise';
  }, []);

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-background p-8 text-center">
      <Logo variant="full" theme="auto" size={32} />
      <div>
        <p className="text-sm font-semibold text-primary">Erro 404</p>
        <h1 className="mt-2 text-2xl font-semibold">Página não encontrada</h1>
        <p className="mt-2 max-w-md text-sm text-muted-foreground">
          O endereço que você abriu não existe ou foi movido.
        </p>
      </div>
      <div className="flex flex-wrap justify-center gap-3">
        <Link
          to="/"
          className="inline-flex min-h-10 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-colors duration-150 hover:bg-primary/90"
        >
          Ir para a página inicial
        </Link>
        <Link
          to={isAuthenticated ? '/painel' : '/login'}
          className="inline-flex min-h-10 items-center rounded-md border border-border px-4 text-sm font-medium transition-colors duration-150 hover:bg-muted"
        >
          {isAuthenticated ? 'Ir para o painel' : 'Entrar'}
        </Link>
      </div>
    </div>
  );
}
