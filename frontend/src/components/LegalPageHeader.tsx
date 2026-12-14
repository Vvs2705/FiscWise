/**
 * Cabeçalho das páginas públicas de texto (Termos, Privacidade).
 * A logo leva à página inicial; "Voltar" retorna à página anterior
 * (ou à inicial, quando a página foi aberta direto por um link).
 */
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Logo } from '@/components/Logo';

export function LegalPageHeader() {
  const navigate = useNavigate();

  function voltar() {
    // history.state.idx vem do React Router: 0 = primeira página desta aba.
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate('/');
  }

  return (
    <header className="border-b border-border">
      <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-4">
        <Link to="/" aria-label="FiscWise, página inicial" className="rounded-md">
          <Logo variant="full" theme="auto" size={28} aria-hidden="true" />
        </Link>
        <button
          type="button"
          onClick={voltar}
          className="flex min-h-10 items-center gap-1.5 rounded-md px-2 text-sm text-muted-foreground transition-colors duration-150 hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Voltar
        </button>
      </div>
    </header>
  );
}
