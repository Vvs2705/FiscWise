import React from 'react';
import { AlertTriangle } from 'lucide-react';
import { captureException } from '@/lib/monitoring';

type Props = {
  children: React.ReactNode;
  /** `page`: tela inteira (fora da casca). `inline`: dentro do <main>, a casca continua. */
  variant?: 'page' | 'inline';
};

/**
 * Tela de erro em português, sem mensagem técnica. O erro vai para o Sentry;
 * a pessoa só vê o que fazer: recarregar ou voltar ao painel.
 */
export class ErrorBoundary extends React.Component<Props, { hasError: boolean }> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    captureException(error, { extra: { componentStack: info.componentStack } });
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    const inline = this.props.variant === 'inline';
    return (
      <div
        role="alert"
        className={
          inline
            ? 'flex min-h-[50vh] items-center justify-center p-6 text-center'
            : 'flex min-h-screen items-center justify-center bg-background p-8 text-center'
        }
      >
        <div className="max-w-sm">
          <div className="mx-auto mb-4 flex h-10 w-10 items-center justify-center rounded-md bg-muted">
            <AlertTriangle className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
          </div>
          <h1 className="text-xl font-semibold text-foreground">Algo deu errado nesta tela</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Seus dados estão salvos. Recarregue a página; se continuar, volte ao painel e tente de novo.
          </p>
          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-colors duration-150 hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            >
              Recarregar
            </button>
            <a
              href="/painel"
              className="inline-flex h-9 items-center rounded-md border border-input bg-card px-4 text-sm font-medium text-foreground transition-colors duration-150 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
            >
              Voltar ao painel
            </a>
          </div>
        </div>
      </div>
    );
  }
}
