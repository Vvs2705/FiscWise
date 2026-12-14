import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { CheckCircle2, Circle, ListChecks, X } from 'lucide-react';
import { useState } from 'react';
import { cn } from '@/lib/utils';
import { getCurrentUser } from '@/lib/auth';
import { fetchFirstSteps, type FirstStep } from '@/features/focus/api';

const DISMISS_PREFIX = 'fiscwise:primeiros-passos-ocultos:';

function dismissKey(): string {
  return `${DISMISS_PREFIX}${getCurrentUser()?.id ?? 'anon'}`;
}

function isDismissed(): boolean {
  try {
    return localStorage.getItem(dismissKey()) === '1';
  } catch {
    return false;
  }
}

/** Abre a tela certa de cada passo; cadastro de cliente já vem aberto. */
function stepTarget(step: FirstStep): { to: string; state?: { openCreate: boolean } } {
  if (step.id === 'clients') return { to: '/clientes', state: { openCreate: true } };
  return { to: step.href };
}

/**
 * "Primeiros passos" da conta nova (PAI-01). Cada item se marca sozinho a
 * partir dos dados reais (GET /focus/first-steps). Some quando os quatro
 * estão feitos, ou quando o usuário oculta.
 */
export function FirstStepsCard() {
  const navigate = useNavigate();
  const [dismissed, setDismissed] = useState(isDismissed);
  const { data } = useQuery({
    queryKey: ['focus-first-steps'],
    queryFn: fetchFirstSteps,
    staleTime: 60_000,
  });

  // Resposta fora do formato (API antiga, proxy): o card some em vez de quebrar o painel.
  if (dismissed || !data || !Array.isArray(data.steps) || data.completed >= data.total) return null;

  const hide = () => {
    try {
      localStorage.setItem(dismissKey(), '1');
    } catch {
      /* sem storage: some só nesta visita */
    }
    setDismissed(true);
  };

  return (
    <section
      aria-labelledby="first-steps-title"
      className="rounded-card border border-primary/25 bg-primary/5 p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="first-steps-title" className="flex items-center gap-2 text-base font-semibold text-foreground">
            <ListChecks className="h-5 w-5 text-primary" aria-hidden="true" />
            Primeiros passos
          </h2>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {data.completed} de {data.total} feitos. Cada item se marca sozinho quando você conclui.
          </p>
        </div>
        <button
          type="button"
          onClick={hide}
          aria-label="Ocultar primeiros passos"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <ol className="mt-4 grid gap-2 sm:grid-cols-2">
        {data.steps.map((step) => {
          const target = stepTarget(step);
          return (
            <li key={step.id}>
              <button
                type="button"
                onClick={() => navigate(target.to, target.state ? { state: target.state } : undefined)}
                className={cn(
                  'flex h-full w-full items-start gap-3 rounded-lg border bg-card p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  step.done ? 'border-success/25' : 'border-border hover:border-primary/40 hover:bg-muted/40',
                )}
              >
                {step.done ? (
                  <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden="true" />
                ) : (
                  <Circle className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground" aria-hidden="true" />
                )}
                <span className="min-w-0">
                  <span className={cn('block text-sm font-medium', step.done ? 'text-muted-foreground line-through' : 'text-foreground')}>
                    {step.label}
                  </span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">{step.description}</span>
                  <span className="sr-only">{step.done ? '(feito)' : '(pendente)'}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
