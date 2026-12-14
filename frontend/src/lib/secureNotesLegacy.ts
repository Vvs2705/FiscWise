/**
 * Notas seguras antigas (SEG-01, decisão D-02b: recurso retirado).
 *
 * O FiscWise guardava senhas de clientes (Gov.br, e-CAC, prefeitura...) em
 * texto puro no localStorage, chave `fw_secure_<escritório>_<cliente>`. O
 * recurso saiu: não se cria nota nova; quem ainda tem notas pode exportar e
 * apagar, e o logout apaga todas deste navegador.
 */

export const SECURE_NOTES_PREFIX = 'fw_secure_';

export interface NotaSeguraAntiga {
  id: string;
  label: string;
  value: string;
}

function chave(tenantId: string, clientId: string): string {
  return `${SECURE_NOTES_PREFIX}${tenantId}_${clientId}`;
}

export function carregarNotasSeguras(tenantId: string, clientId: string): NotaSeguraAntiga[] {
  try {
    const raw = localStorage.getItem(chave(tenantId, clientId));
    if (!raw) return [];
    const lista = JSON.parse(raw) as unknown;
    return Array.isArray(lista) ? (lista as NotaSeguraAntiga[]) : [];
  } catch {
    return [];
  }
}

export function apagarNotasSeguras(tenantId: string, clientId: string): void {
  try {
    localStorage.removeItem(chave(tenantId, clientId));
  } catch {
    // storage bloqueado: nada a apagar
  }
}

/** Logout: apaga as notas de todos os escritórios e clientes deste navegador. */
export function apagarTodasNotasSeguras(): void {
  try {
    const chaves: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const k = localStorage.key(i);
      if (k?.startsWith(SECURE_NOTES_PREFIX)) chaves.push(k);
    }
    chaves.forEach((k) => localStorage.removeItem(k));
  } catch {
    // storage bloqueado: nada a apagar
  }
}

export function textoExportacaoNotas(clientName: string, notas: NotaSeguraAntiga[]): string {
  return [
    `=== Notas seguras — ${clientName} ===`,
    `Exportado em: ${new Date().toLocaleString('pt-BR')}`,
    '',
    ...notas.map((n) => `${n.label || '(sem rótulo)'}: ${n.value}`),
    '',
    'Este arquivo contém senhas. Guarde num gerenciador de senhas e apague este arquivo depois.',
  ].join('\n');
}

/** Baixa o arquivo .txt com as notas (o chamador apaga do navegador em seguida). */
export function baixarNotas(clientName: string, notas: NotaSeguraAntiga[]): void {
  const blob = new Blob([textoExportacaoNotas(clientName, notas)], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `notas-seguras-${clientName.replace(/\s+/g, '-').toLowerCase()}.txt`;
  a.click();
  URL.revokeObjectURL(url);
}
