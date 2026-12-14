import { useId } from 'react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

export const TERMS_REQUIRED_MESSAGE =
  'Para continuar, aceite os Termos de Uso, o Acordo de Tratamento de Dados e a Política de Privacidade.';

const DOC_LINK =
  'rounded-sm font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

/**
 * Aceite dos documentos legais no cadastro (CAD-03, CAD-04): a caixa fica
 * dentro do rótulo, com área de toque de 40 px, e o erro é ligado a ela.
 */
export function TermsConsent({
  checked,
  onChange,
  error,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  error?: string;
}) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="flex cursor-pointer items-start gap-2">
        <span className="-ml-2.5 flex h-10 w-10 shrink-0 items-center justify-center">
          <input
            id={id}
            type="checkbox"
            checked={checked}
            onChange={(e) => onChange(e.target.checked)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            className={cn(
              'h-5 w-5 cursor-pointer rounded-sm accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
            )}
          />
        </span>
        <span className="pt-2.5 text-sm leading-relaxed text-muted-foreground">
          Li e aceito os{' '}
          <Link to="/termos" target="_blank" className={DOC_LINK}>
            Termos de Uso
          </Link>
          , o{' '}
          <Link to="/dpa" target="_blank" className={DOC_LINK}>
            Acordo de Tratamento de Dados
          </Link>{' '}
          e a{' '}
          <Link to="/privacidade" target="_blank" className={DOC_LINK}>
            Política de Privacidade
          </Link>
          .
        </span>
      </label>
      {error && (
        <p id={errorId} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
