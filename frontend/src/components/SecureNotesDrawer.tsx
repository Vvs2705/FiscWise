/**
 * SecureNotesDrawer — notas seguras RETIRADAS (SEG-01, decisão D-02b).
 *
 * O recurso guardava senhas de clientes em texto puro no localStorage. Não
 * aceita mais notas novas: quem ainda tem notas de um cliente vê um aviso
 * único com "Exportar e apagar deste navegador"; o logout apaga todas
 * (lib/auth.ts). Não há cofre no servidor.
 */

import { useEffect, useState } from 'react';
import { X, Lock, Download, AlertTriangle, Check } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { getTenantId } from '@/lib/auth';
import {
  apagarNotasSeguras,
  baixarNotas,
  carregarNotasSeguras,
  type NotaSeguraAntiga,
} from '@/lib/secureNotesLegacy';

interface SecureNotesDrawerProps {
  open: boolean;
  onClose: () => void;
  clientId: string;
  clientName: string;
}

export function SecureNotesDrawer({ open, onClose, clientId, clientName }: SecureNotesDrawerProps) {
  const tenantId = getTenantId() ?? 'unknown';
  const [notes, setNotes] = useState<NotaSeguraAntiga[]>([]);
  const [exportado, setExportado] = useState(false);

  useEffect(() => {
    if (open) {
      setNotes(carregarNotasSeguras(tenantId, clientId));
      setExportado(false);
    }
  }, [open, tenantId, clientId]);

  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [open, onClose]);

  function handleExportarEApagar() {
    baixarNotas(clientName, notes);
    apagarNotasSeguras(tenantId, clientId);
    setNotes([]);
    setExportado(true);
  }

  if (!open) return null;

  return (
    <>
      <div className="fixed inset-0 z-40 bg-black/40" onClick={onClose} aria-hidden="true" />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="secure-notes-title"
        className="fixed right-0 top-0 z-50 flex h-full w-full max-w-sm flex-col border-l bg-background shadow-md"
      >
        <div className="flex shrink-0 items-start justify-between border-b px-5 py-4">
          <div className="flex items-center gap-2">
            <Lock className="h-4 w-4 text-muted-foreground" />
            <div>
              <h2 id="secure-notes-title" className="text-sm font-semibold">
                Notas seguras
              </h2>
              <p className="max-w-[180px] truncate text-xs text-muted-foreground">{clientName}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 opacity-70 hover:opacity-100"
            aria-label="Fechar"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {notes.length > 0 ? (
            <>
              <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/10 p-3">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
                <div className="space-y-2 text-sm leading-relaxed">
                  <p className="font-semibold">As notas seguras foram retiradas do FiscWise.</p>
                  <p>
                    Senhas de clientes não devem ficar guardadas no navegador. Exporte{' '}
                    {notes.length === 1 ? 'a nota' : `as ${notes.length} notas`} deste cliente para um
                    arquivo, passe para um gerenciador de senhas e apague o arquivo depois.
                  </p>
                  <p className="text-muted-foreground">
                    Ao sair do FiscWise, as notas deste navegador são apagadas de qualquer forma.
                  </p>
                </div>
              </div>

              <ul className="space-y-1 text-sm" aria-label="Notas guardadas neste navegador">
                {notes.map((n) => (
                  <li key={n.id} className="rounded border bg-muted/30 px-3 py-2">
                    {n.label || '(sem rótulo)'}
                  </li>
                ))}
              </ul>

              <Button type="button" className="w-full" onClick={handleExportarEApagar}>
                <Download className="mr-1.5 h-4 w-4" />
                Exportar e apagar deste navegador
              </Button>
            </>
          ) : (
            <div className="flex flex-col items-center justify-center py-10 text-center">
              {exportado ? (
                <>
                  <Check className="mb-3 h-10 w-10 text-success" />
                  <p className="text-sm font-medium">Notas exportadas e apagadas deste navegador.</p>
                </>
              ) : (
                <>
                  <Lock className="mb-3 h-10 w-10 text-muted-foreground/30" />
                  <p className="text-sm font-medium">As notas seguras foram retiradas do FiscWise.</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Para senhas de clientes, use um gerenciador de senhas.
                  </p>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
