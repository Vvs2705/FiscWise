import { Eye, EyeOff } from 'lucide-react';

/**
 * Botão de mostrar/ocultar senha dentro do campo (CAD-03): alcançável pelo
 * Tab, com área de 36 px e estado anunciado (aria-pressed).
 */
export function PasswordToggle({
  shown,
  onToggle,
  controls,
}: {
  shown: boolean;
  onToggle: () => void;
  /** id(s) dos campos que o botão controla, separados por espaço. */
  controls: string;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      className="absolute right-1 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      aria-label={shown ? 'Ocultar senha' : 'Mostrar senha'}
      aria-pressed={shown}
      aria-controls={controls}
    >
      {shown ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
    </button>
  );
}
