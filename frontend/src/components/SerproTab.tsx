import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { KeyRound, PlugZap, Trash2 } from 'lucide-react';
import { getApiErrorMessage } from '@/lib/api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonList } from '@/components/ui/LoadingSkeleton';
import { SimulationNotice } from '@/components/ui/OperationalStates';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { useCertificadosCofre } from '@/lib/hooks/useCertificados';
import {
  useApagarSerpro,
  useSalvarSerpro,
  useSerproCredenciais,
  useTestarSerpro,
} from '@/lib/hooks/useSerpro';

const somenteDigitos = (v: string) => v.replace(/\D/g, '');

function formatarCnpj(v: string | null | undefined): string {
  const d = somenteDigitos(v ?? '');
  if (d.length !== 14) return v ?? '';
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
}

function dataCurta(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString('pt-BR') : '';
}

/**
 * Configurações > Integração SERPRO (Lote N2, ECAC-02).
 * Cada escritório contrata o próprio Integra Contador do SERPRO e cadastra
 * aqui a Consumer Key, o Consumer Secret e o e-CNPJ do cofre A1 usado no TLS
 * mútuo. Chave e segredo vão cifrados para o servidor e nunca voltam.
 */
export function SerproTab() {
  const { data, isLoading, isError, refetch } = useSerproCredenciais();
  const certificados = useCertificadosCofre({ escopo: 'escritorio' });
  const salvar = useSalvarSerpro();
  const apagar = useApagarSerpro();
  const testar = useTestarSerpro();
  const { confirm, confirmDialog } = useConfirm();

  const [consumerKey, setConsumerKey] = useState('');
  const [consumerSecret, setConsumerSecret] = useState('');
  const [certificadoId, setCertificadoId] = useState('');
  const [contratante, setContratante] = useState('');
  const [autor, setAutor] = useState('');
  const [erros, setErros] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!data) return;
    setCertificadoId(data.certificado_id ?? '');
    setContratante(formatarCnpj(data.contratante_cnpj));
    setAutor(formatarCnpj(data.autor_pedido_cnpj));
  }, [data]);

  if (isLoading) return <SkeletonList count={2} />;
  if (isError || !data) {
    return <ErrorState title="Não foi possível carregar a integração com o SERPRO." onRetry={() => refetch()} />;
  }

  const certsValidos = (certificados.data ?? []).filter((c) => c.status === 'valido');

  async function enviar(e: React.FormEvent) {
    e.preventDefault();
    const novosErros: Record<string, string> = {};
    if (!data?.configurado && !consumerKey.trim()) novosErros.key = 'Informe a Consumer Key.';
    if (!data?.configurado && !consumerSecret.trim()) novosErros.secret = 'Informe o Consumer Secret.';
    if (!certificadoId) novosErros.cert = 'Escolha o certificado do escritório.';
    if (somenteDigitos(contratante).length !== 14) novosErros.contratante = 'CNPJ com 14 dígitos.';
    if (somenteDigitos(autor).length !== 14) novosErros.autor = 'CNPJ com 14 dígitos.';
    setErros(novosErros);
    if (Object.keys(novosErros).length) return;
    try {
      await salvar.mutateAsync({
        consumer_key: consumerKey.trim() || undefined,
        consumer_secret: consumerSecret.trim() || undefined,
        certificado_id: certificadoId,
        contratante_cnpj: somenteDigitos(contratante),
        autor_pedido_cnpj: somenteDigitos(autor),
      });
      setConsumerKey('');
      setConsumerSecret('');
      toast.success('Credenciais do SERPRO salvas.');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível salvar as credenciais.'));
    }
  }

  async function testarConexao() {
    try {
      const r = await testar.mutateAsync();
      if (r.ok) toast.success(r.mensagem);
      else toast.error(r.mensagem);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível testar a conexão.'));
    }
  }

  async function remover() {
    const ok = await confirm({
      title: 'Remover as credenciais do SERPRO?',
      description: 'As consultas ao e-CAC e à Caixa Postal param até você cadastrar de novo.',
      confirmLabel: 'Remover',
      destructive: true,
    });
    if (!ok) return;
    try {
      await apagar.mutateAsync();
      toast.success('Credenciais removidas.');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível remover as credenciais.'));
    }
  }

  return (
    <div className="space-y-4">
      {confirmDialog}
      {data.ambiente_teste && (
        <SimulationNotice>
          Ambiente de demonstração do SERPRO ativo: as consultas usam dados simulados, não a Receita Federal.
        </SimulationNotice>
      )}

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <KeyRound className="h-4 w-4" aria-hidden="true" />
            Integração SERPRO (e-CAC e Caixa Postal)
          </CardTitle>
          {data.configurado ? (
            <Badge variant={data.ultimo_teste_ok === false ? 'danger' : 'success'}>
              {data.ultimo_teste_ok === false ? 'Teste falhou' : 'Configurada'}
            </Badge>
          ) : (
            <Badge variant="neutral">Não configurada</Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          <p className="text-muted-foreground">
            O FiscWise consulta a situação fiscal e a Caixa Postal dos clientes pela API oficial do SERPRO
            (Integra Contador), com o contrato do próprio escritório. Cada cliente precisa dar procuração
            eletrônica ao escritório no e-CAC. A chave e o segredo são guardados cifrados e não voltam para a tela.
          </p>

          {data.configurado && (
            <dl className="grid gap-2 rounded-lg border p-3 sm:grid-cols-2">
              <div>
                <dt className="text-xs text-muted-foreground">Consumer Key</dt>
                <dd>•••• {data.consumer_key_final}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Certificado</dt>
                <dd>
                  {data.certificado_titular ?? 'Certificado removido: escolha outro'}
                  {data.certificado_valido_ate && ` (vence em ${dataCurta(data.certificado_valido_ate)})`}
                </dd>
              </div>
              {data.ultimo_teste_em && (
                <div>
                  <dt className="text-xs text-muted-foreground">Último teste</dt>
                  <dd>
                    {dataCurta(data.ultimo_teste_em)}: {data.ultimo_teste_ok ? 'aprovado' : 'falhou'}
                  </dd>
                </div>
              )}
            </dl>
          )}

          <form className="grid gap-3 sm:grid-cols-2" onSubmit={enviar} noValidate>
            <FormField
              label="Consumer Key"
              htmlFor="serpro-key"
              error={erros.key}
              hint={data.configurado ? 'Deixe em branco para manter a atual.' : undefined}
              required={!data.configurado}
            >
              <Input
                id="serpro-key"
                autoComplete="off"
                spellCheck={false}
                value={consumerKey}
                onChange={(e) => setConsumerKey(e.target.value)}
                invalid={!!erros.key}
              />
            </FormField>
            <FormField
              label="Consumer Secret"
              htmlFor="serpro-secret"
              error={erros.secret}
              hint={data.configurado ? 'Deixe em branco para manter o atual.' : undefined}
              required={!data.configurado}
            >
              <Input
                id="serpro-secret"
                type="password"
                autoComplete="new-password"
                value={consumerSecret}
                onChange={(e) => setConsumerSecret(e.target.value)}
                invalid={!!erros.secret}
              />
            </FormField>
            <FormField
              label="Certificado do escritório (e-CNPJ)"
              htmlFor="serpro-cert"
              error={erros.cert}
              hint={certsValidos.length ? undefined : 'Envie o e-CNPJ do escritório em Certificados > Cofre A1.'}
              required
              className="sm:col-span-2"
            >
              <Select
                id="serpro-cert"
                value={certificadoId}
                onChange={(e) => setCertificadoId(e.target.value)}
                aria-invalid={erros.cert ? true : undefined}
              >
                <option value="">Escolha…</option>
                {certsValidos.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.titular_nome ?? 'Certificado'} (vence em {dataCurta(c.valido_ate)})
                  </option>
                ))}
              </Select>
            </FormField>
            <FormField label="CNPJ do contratante" htmlFor="serpro-contratante" error={erros.contratante} required>
              <Input
                id="serpro-contratante"
                inputMode="numeric"
                value={contratante}
                onChange={(e) => setContratante(e.target.value)}
                onBlur={() => setContratante(formatarCnpj(contratante))}
                invalid={!!erros.contratante}
              />
            </FormField>
            <FormField label="CNPJ do autor do pedido" htmlFor="serpro-autor" error={erros.autor} required>
              <Input
                id="serpro-autor"
                inputMode="numeric"
                value={autor}
                onChange={(e) => setAutor(e.target.value)}
                onBlur={() => setAutor(formatarCnpj(autor))}
                invalid={!!erros.autor}
              />
            </FormField>
            <div className="flex flex-wrap gap-2 sm:col-span-2">
              <Button type="submit" disabled={salvar.isPending}>
                {salvar.isPending ? 'Salvando…' : 'Salvar'}
              </Button>
              {data.configurado && (
                <>
                  <Button type="button" variant="outline" onClick={testarConexao} disabled={testar.isPending}>
                    <PlugZap className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {testar.isPending ? 'Testando…' : 'Testar conexão'}
                  </Button>
                  <Button type="button" variant="ghost" onClick={remover} disabled={apagar.isPending}>
                    <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    Remover
                  </Button>
                </>
              )}
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
