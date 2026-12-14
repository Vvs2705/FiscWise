import { useState } from 'react';
import { toast } from 'sonner';
import { Copy, Mail, RotateCw, Trash2, UserPlus, Users, X } from 'lucide-react';
import { getApiErrorMessage } from '@/lib/api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonList } from '@/components/ui/LoadingSkeleton';
import {
  useCancelarConvite,
  useConvidar,
  useEquipe,
  useReenviarConvite,
  useRemoverMembro,
  type ConviteCriado,
  type MembroEquipe,
  type PapelConvite,
} from '@/lib/hooks/useEquipe';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function dataCurta(iso: string | null): string {
  if (!iso) return '';
  return new Date(iso).toLocaleDateString('pt-BR');
}

/** Aba Equipe em Configurações (Lote N5, EQP-01). */
export function EquipeTab() {
  const { data, isLoading, isError, refetch } = useEquipe();
  const convidar = useConvidar();
  const reenviar = useReenviarConvite();
  const cancelar = useCancelarConvite();
  const remover = useRemoverMembro();

  const [email, setEmail] = useState('');
  const [nome, setNome] = useState('');
  const [papel, setPapel] = useState<PapelConvite>('member');
  const [erroEmail, setErroEmail] = useState<string | null>(null);
  const [linkManual, setLinkManual] = useState<string | null>(null);
  const [removendo, setRemovendo] = useState<MembroEquipe | null>(null);

  if (isLoading) return <SkeletonList count={3} />;
  if (isError || !data) {
    return <ErrorState title="Não foi possível carregar a equipe." onRetry={() => refetch()} />;
  }

  const ativos = data.membros.filter((m) => m.is_active);
  const removidos = data.membros.filter((m) => !m.is_active);
  const ocupadas = data.usados + data.convites_pendentes;
  const semVaga = data.limite !== null && ocupadas >= data.limite;

  function depoisDoEnvio(r: ConviteCriado, acao: string) {
    if (r.email_enviado) {
      toast.success(`${acao} para ${r.convite.email}.`);
      setLinkManual(null);
    } else {
      toast.warning('O e-mail não saiu. Copie o link abaixo e envie para a pessoa.');
      setLinkManual(r.link_convite);
    }
  }

  async function enviarConvite(e: React.FormEvent) {
    e.preventDefault();
    const limpo = email.trim();
    if (!EMAIL_RE.test(limpo)) {
      setErroEmail('Informe um e-mail válido.');
      return;
    }
    setErroEmail(null);
    try {
      const r = await convidar.mutateAsync({ email: limpo, full_name: nome.trim() || undefined, role: papel });
      depoisDoEnvio(r, 'Convite enviado');
      setEmail('');
      setNome('');
      setPapel('member');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível enviar o convite.'));
    }
  }

  async function reenviarConvite(id: string) {
    try {
      depoisDoEnvio(await reenviar.mutateAsync(id), 'Convite reenviado');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível reenviar o convite.'));
    }
  }

  async function cancelarConvite(id: string) {
    try {
      await cancelar.mutateAsync(id);
      toast.success('Convite cancelado. O link deixou de valer.');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível cancelar o convite.'));
    }
  }

  async function confirmarRemocao() {
    if (!removendo) return;
    try {
      await remover.mutateAsync(removendo.id);
      toast.success(`${removendo.full_name || removendo.email} não tem mais acesso ao escritório.`);
      setRemovendo(null);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível remover esta pessoa.'));
    }
  }

  async function copiarLink() {
    if (!linkManual) return;
    try {
      await navigator.clipboard.writeText(linkManual);
      toast.success('Link copiado.');
    } catch {
      toast.error('Não foi possível copiar. Selecione o link e copie manualmente.');
    }
  }

  function podeRemover(m: MembroEquipe): boolean {
    if (!data?.pode_gerenciar || m.voce || m.role === 'owner' || !m.is_active) return false;
    return m.role !== 'admin' || data.pode_convidar_admin;
  }

  return (
    <div className="space-y-6">
      <Card className="border-border/60 bg-card">
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base font-semibold">
            <Users className="h-4 w-4" aria-hidden="true" />
            Equipe do escritório
          </CardTitle>
          <p className="text-sm text-muted-foreground">
            {data.limite === null
              ? `${data.usados} ${data.usados === 1 ? 'pessoa' : 'pessoas'} na equipe. Seu plano não limita usuários.`
              : `${data.usados} de ${data.limite} usuários do plano em uso` +
                (data.convites_pendentes > 0
                  ? `, mais ${data.convites_pendentes} ${data.convites_pendentes === 1 ? 'convite pendente' : 'convites pendentes'}.`
                  : '.')}
          </p>
        </CardHeader>
        <CardContent>
          {ativos.length === 0 ? (
            <EmptyState title="Ninguém na equipe ainda." icon={Users} />
          ) : (
            <ul className="divide-y divide-border">
              {ativos.map((m) => (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">
                      {m.full_name || m.email}
                      {m.voce && <span className="ml-1 text-muted-foreground">(você)</span>}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={m.role === 'owner' ? 'primary' : 'neutral'}>{m.papel}</Badge>
                    {podeRemover(m) && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setRemovendo(m)}
                        aria-label={`Remover ${m.full_name || m.email} da equipe`}
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                        Remover
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {data.pode_gerenciar && (
        <Card className="border-border/60 bg-card">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base font-semibold">
              <UserPlus className="h-4 w-4" aria-hidden="true" />
              Convidar para a equipe
            </CardTitle>
            <p className="text-sm text-muted-foreground">
              A pessoa recebe um link por e-mail, válido por 7 dias, para escolher a senha e entrar.
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            {semVaga ? (
              <p role="status" className="rounded-md border border-warning/25 bg-warning/10 p-3 text-sm text-warning">
                Todos os usuários do seu plano já estão em uso (contando convites pendentes). Cancele um
                convite, remova alguém ou mude de plano na aba Plano.
              </p>
            ) : (
              <form onSubmit={enviarConvite} className="grid gap-4 sm:grid-cols-2" noValidate>
                <FormField label="E-mail" htmlFor="convite-email" error={erroEmail ?? undefined} required>
                  <Input
                    id="convite-email"
                    type="email"
                    autoComplete="off"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="nome@escritorio.com.br"
                    aria-invalid={erroEmail ? true : undefined}
                    aria-describedby={erroEmail ? 'convite-email-error' : undefined}
                  />
                </FormField>
                <FormField label="Nome (opcional)" htmlFor="convite-nome">
                  <Input
                    id="convite-nome"
                    autoComplete="off"
                    value={nome}
                    onChange={(e) => setNome(e.target.value)}
                  />
                </FormField>
                <FormField
                  label="Papel"
                  htmlFor="convite-papel"
                  hint={
                    papel === 'admin'
                      ? 'Administrador também convida e remove contadores.'
                      : 'Contador usa o sistema no dia a dia, sem gerenciar a equipe.'
                  }
                >
                  <Select id="convite-papel" value={papel} onChange={(e) => setPapel(e.target.value as PapelConvite)}>
                    <option value="member">Contador</option>
                    {data.pode_convidar_admin && <option value="admin">Administrador</option>}
                  </Select>
                </FormField>
                <div className="flex items-end">
                  <Button type="submit" loading={convidar.isPending} className="w-full sm:w-auto">
                    <Mail className="h-4 w-4" aria-hidden="true" />
                    Enviar convite
                  </Button>
                </div>
              </form>
            )}

            {linkManual && (
              <div className="space-y-2 rounded-md border border-border bg-muted/40 p-3" role="status">
                <p className="text-sm">
                  O e-mail não pôde ser enviado agora. Envie este link para a pessoa por outro canal:
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <code className="min-w-0 flex-1 break-all rounded bg-background px-2 py-1 text-xs">{linkManual}</code>
                  <Button variant="outline" size="sm" onClick={copiarLink}>
                    <Copy className="h-4 w-4" aria-hidden="true" />
                    Copiar
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setLinkManual(null)} aria-label="Fechar aviso do link">
                    <X className="h-4 w-4" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            )}

            <div>
              <h3 className="mb-2 text-sm font-semibold">Convites pendentes</h3>
              {data.convites.length === 0 ? (
                <p className="text-sm text-muted-foreground">Nenhum convite pendente.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {data.convites.map((c) => (
                    <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">{c.full_name || c.email}</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {c.email} · {c.papel} ·{' '}
                          {c.status === 'expired' ? 'expirou' : `vale até ${dataCurta(c.expires_at)}`}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {c.status === 'expired' && <Badge variant="warning">Expirado</Badge>}
                        {(c.role !== 'admin' || data.pode_convidar_admin) && (
                          <>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => reenviarConvite(c.id)}
                              disabled={reenviar.isPending}
                            >
                              <RotateCw className="h-4 w-4" aria-hidden="true" />
                              Reenviar
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => cancelarConvite(c.id)}
                              disabled={cancelar.isPending}
                            >
                              Cancelar
                            </Button>
                          </>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {removidos.length > 0 && (
              <p className="text-xs text-muted-foreground">
                {removidos.length} {removidos.length === 1 ? 'pessoa removida' : 'pessoas removidas'} da equipe. Para
                trazer alguém de volta, envie um convite novo para o mesmo e-mail.
              </p>
            )}
          </CardContent>
        </Card>
      )}

      <Dialog
        open={removendo !== null}
        onClose={() => setRemovendo(null)}
        title="Remover da equipe?"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemovendo(null)}>
              Voltar
            </Button>
            <Button variant="destructive" loading={remover.isPending} onClick={confirmarRemocao}>
              Remover
            </Button>
          </div>
        }
      >
        <p className="text-sm">
          {removendo?.full_name || removendo?.email} perde o acesso ao escritório na hora e as sessões abertas são
          encerradas. Nada do que a pessoa fez é apagado, e ela pode voltar por um convite novo.
        </p>
      </Dialog>
    </div>
  );
}
