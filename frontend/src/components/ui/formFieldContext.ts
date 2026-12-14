import { createContext, useContext } from 'react';

/**
 * Liga o campo à mensagem (CAD-03): o Input com o mesmo id do `htmlFor` lê
 * daqui o `aria-describedby` e o `aria-invalid`, sem cada tela repetir isso.
 */
export interface FormFieldContextValue {
  id: string;
  messageId?: string;
  invalid: boolean;
}

export const FormFieldContext = createContext<FormFieldContextValue | null>(null);

/** ARIA que o campo `id` herda do FormField em volta (vazio se não houver). */
export function useFormFieldAria(id: string | undefined): {
  'aria-describedby'?: string;
  'aria-invalid'?: true;
} {
  const ctx = useContext(FormFieldContext);
  if (!ctx || !id || ctx.id !== id) return {};
  return {
    ...(ctx.messageId ? { 'aria-describedby': ctx.messageId } : {}),
    ...(ctx.invalid ? { 'aria-invalid': true as const } : {}),
  };
}

