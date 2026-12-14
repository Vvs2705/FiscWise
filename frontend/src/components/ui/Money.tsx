import { HTMLAttributes } from 'react';
import { cn } from '@/lib/utils';
import { formatBRL } from '@/lib/format';

interface MoneyProps extends Omit<HTMLAttributes<HTMLSpanElement>, 'children'> {
  value: string | number | null | undefined;
}

/** Valor em reais no formato único do sistema: mono e tabular (FIN-01). */
export function Money({ value, className, ...props }: MoneyProps) {
  return (
    <span className={cn('whitespace-nowrap font-mono tabular-nums', className)} {...props}>
      {formatBRL(value)}
    </span>
  );
}
