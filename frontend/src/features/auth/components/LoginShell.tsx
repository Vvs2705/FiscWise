import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Logo } from '@/components/Logo';
import { ThemeToggle } from '@/components/ThemeToggle';
import { COMPANY_ADDRESS, COMPANY_CNPJ } from '@/lib/company';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background';

/** Logo com wordmark navy no claro e claro no escuro. */
export function LoginLogo({ size = 28 }: { size?: number }) {
  return <Logo variant="full" theme="auto" size={size} />;
}

/** Topo da coluna do formulário: marca (link para a página inicial) e tema. O cadastro fica abaixo do botão Entrar. */
export function LoginTopBar() {
  return (
    <header className="flex h-16 w-full shrink-0 items-center justify-between gap-4">
      <Link to="/" aria-label="FiscWise, página inicial" className={`shrink-0 rounded-md ${FOCUS_RING}`}>
        <LoginLogo aria-hidden="true" />
      </Link>
      <ThemeToggle />
    </header>
  );
}

/** Rodapé de uma linha. */
export function LoginFooter() {
  const link = `rounded-sm hover:text-foreground ${FOCUS_RING}`;
  return (
    <footer className="w-full">
      <div className="mx-auto flex w-full max-w-7xl flex-wrap items-center gap-x-3 gap-y-1 px-4 py-4 text-xs text-muted-foreground sm:gap-x-2 sm:px-6 lg:px-10">
        <span className="inline-flex items-center gap-2 whitespace-nowrap">
          <span>© {new Date().getFullYear()} FiscWise</span>
          <span aria-hidden="true">·</span>
          <a
            href="https://vstack-solutions.com.br"
            target="_blank"
            rel="noopener noreferrer"
            className={link}
          >
            Vstack Solutions
          </a>
        </span>
        <span aria-hidden="true" className="hidden sm:inline">
          ·
        </span>
        {/* Identificação do fornecedor (Decreto 7.962/2013, art. 2º). */}
        <span>
          CNPJ {COMPANY_CNPJ} · {COMPANY_ADDRESS}
        </span>
        <span aria-hidden="true" className="hidden sm:inline">
          ·
        </span>
        <span className="inline-flex items-center gap-2 whitespace-nowrap">
          <Link to="/termos" className={link}>
            Termos
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/privacidade" className={link}>
            Privacidade
          </Link>
          <span aria-hidden="true">·</span>
          {/* Página estática (precos.html), fora do roteador do app. */}
          <a href="/precos" className={link}>
            Preços
          </a>
        </span>
      </div>
    </footer>
  );
}

/**
 * Casca única das telas de entrada (CAD-05): mesma barra do topo, coluna do
 * formulário de até 420 px e rodapé do login. Com `aside` (login e cadastro),
 * a prova do produto ocupa a metade direita em telas largas.
 */
export function AuthPage({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <main className={aside ? 'grid flex-1 grid-cols-1 lg:grid-cols-2' : 'flex flex-1 flex-col'}>
        <section className="flex flex-1 flex-col px-4 sm:px-6 lg:px-12">
          <div className="mx-auto flex w-full max-w-[420px] flex-1 flex-col">
            <LoginTopBar />
            <div className="flex flex-1 items-start py-8 lg:items-center lg:py-10">
              <div className="w-full">{children}</div>
            </div>
          </div>
        </section>
        {aside}
      </main>
      <LoginFooter />
    </div>
  );
}

/** Link discreto "Voltar para o login", usado abaixo dos formulários. */
export function BackToLogin({ to = '/login', label = 'Voltar para o login' }: { to?: string; label?: string }) {
  return (
    <Link
      to={to}
      className={`mt-6 inline-flex h-10 items-center gap-1.5 rounded-md text-sm font-medium text-primary underline-offset-4 hover:underline ${FOCUS_RING}`}
    >
      <ArrowLeft className="h-4 w-4" aria-hidden="true" />
      {label}
    </Link>
  );
}
