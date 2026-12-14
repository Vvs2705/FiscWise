import type { ReactNode } from 'react';
import { FormFieldContext, type FormFieldContextValue } from './formFieldContext';
import { cn } from '@/lib/utils';

interface FormFieldProps {
  label: ReactNode;
  htmlFor?: string;
  error?: string;
  /** Texto de ajuda exibido abaixo do campo (oculto quando há erro). */
  hint?: string;
  required?: boolean;
  /** Conteúdo extra ao lado do rótulo (ex.: link "Esqueci minha senha"). */
  labelAside?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function FormField({
  label,
  htmlFor,
  error,
  hint,
  required,
  labelAside,
  children,
  className,
}: FormFieldProps) {
  const hasMessage = Boolean(error || hint);
  const messageId = htmlFor && hasMessage ? `${htmlFor}-${error ? 'error' : 'hint'}` : undefined;
  const ctx: FormFieldContextValue | null = htmlFor
    ? { id: htmlFor, messageId, invalid: Boolean(error) }
    : null;

  const labelEl = (
    <label htmlFor={htmlFor} className="text-sm font-medium leading-none text-foreground">
      {label}
      {required && <span className="ml-1 text-destructive" aria-hidden="true">*</span>}
    </label>
  );

  return (
    <div className={cn('space-y-1.5', className)}>
      {labelAside ? (
        <div className="flex items-center justify-between gap-3">
          {labelEl}
          {labelAside}
        </div>
      ) : (
        labelEl
      )}
      <FormFieldContext.Provider value={ctx}>{children}</FormFieldContext.Provider>
      {error ? (
        <p id={messageId} className="text-xs text-destructive" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p id={messageId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
