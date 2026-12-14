import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export {
  /** @deprecated use `maskBRLInput` de `@/lib/format`. */
  maskBRLInput as formatCurrencyBRL,
  /** @deprecated use `parseBRL` de `@/lib/format`. */
  parseBRL as parseCurrencyBRL,
} from './format';
