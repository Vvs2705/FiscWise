import { Link } from 'react-router-dom';
import { ArrowRight, CheckCircle, Shield } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Skeleton } from '@/components/ui/LoadingSkeleton';

/**
 * Saúde da carteira (PAI-02, decisão D-11): só as contagens reais por fator.
 * Não há pontuação de 0 a 100: um número inventado parecia medição e não era.
 */
export interface PortfolioFactor {
  id: string;
  label: string;
  count: number;
  status: 'warning' | 'critical';
  /** Para onde ir resolver. */
  href?: string;
  /** Ação no lugar do link (ex.: abrir o Modo Foco). */
  onAction?: () => void;
  actionLabel: string;
}

interface PortfolioRiskCardProps {
  factors: PortfolioFactor[];
  isLoading?: boolean;
}

const STATUS_CLASSES: Record<PortfolioFactor['status'], { dot: string; count: string }> = {
  critical: { dot: 'bg-destructive', count: 'text-destructive' },
  warning: { dot: 'bg-warning', count: 'text-warning' },
};

const ACTION_CLASSES =
  'inline-flex h-8 shrink-0 items-center gap-1 rounded-md border border-input bg-card px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

export function PortfolioRiskCard({ factors, isLoading }: PortfolioRiskCardProps) {
  const active = factors.filter((factor) => factor.count > 0);

  return (
    <section
      aria-labelledby="portfolio-health-title"
      className="space-y-4 rounded-card border border-border bg-card p-5 shadow-token-sm"
    >
      <div>
        <h2 id="portfolio-health-title" className="flex items-center gap-2 text-base font-semibold text-foreground">
          <Shield className="h-5 w-5 text-primary" aria-hidden="true" />
          Saúde da carteira
        </h2>
        <p className="mt-0.5 text-sm text-muted-foreground">
          Quantos itens de cada tipo pedem ação hoje.
        </p>
      </div>

      {isLoading ? (
        <div role="status" aria-label="Carregando" className="space-y-2">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-12 w-full rounded-lg" />
          ))}
        </div>
      ) : active.length === 0 ? (
        <div className="flex items-start gap-2.5 rounded-card border border-success/20 bg-success/5 p-4 text-sm">
          <CheckCircle className="h-5 w-5 shrink-0 text-success" aria-hidden="true" />
          <div>
            <p className="font-medium text-foreground">Nada pendente na carteira</p>
            <p className="mt-0.5 text-muted-foreground">
              Sem obrigações em atraso, documentos para conferir, certificados perto de vencer ou honorários atrasados.
            </p>
          </div>
        </div>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {active.map((factor) => {
            const classes = STATUS_CLASSES[factor.status];
            return (
              <li key={factor.id} className="flex items-center justify-between gap-3 px-3 py-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className={cn('h-2 w-2 shrink-0 rounded-full', classes.dot)} aria-hidden="true" />
                  <span className={cn('text-lg font-semibold tabular-nums', classes.count)}>{factor.count}</span>
                  <span className="truncate text-sm text-foreground">{factor.label}</span>
                </div>
                {factor.onAction ? (
                  <button type="button" onClick={factor.onAction} className={ACTION_CLASSES}>
                    {factor.actionLabel}
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </button>
                ) : factor.href ? (
                  <Link to={factor.href} className={ACTION_CLASSES}>
                    {factor.actionLabel}
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
