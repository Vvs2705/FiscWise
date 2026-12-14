import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { useFiscalSituation, useRefreshFiscalSituation } from '../hooks/useEcac';
import { RefreshCw, CheckCircle2, AlertCircle, FileDown } from 'lucide-react';
import { ecacService } from '../services/ecac.service';
import { toast } from 'sonner';
import { getApiErrorMessage } from '@/lib/api';
import { SimulationNotice } from '@/components/ui/OperationalStates';
import { LoadingState } from '@/components/ui/OperationalStates';

interface FiscalSituationCardProps {
  clientId: string;
}

export function FiscalSituationCard({ clientId }: FiscalSituationCardProps) {
  const { data: situation, isLoading, refetch } = useFiscalSituation(clientId);
  const refresh = useRefreshFiscalSituation();

  const handleRefresh = async () => {
    try {
      await refresh.mutateAsync(clientId);
      toast.success('Consulta pedida ao SERPRO. O resultado aparece em instantes.');
      // A consulta roda na fila do servidor: confere de novo em alguns segundos.
      window.setTimeout(() => refetch(), 6000);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Erro ao consultar e-CAC.'));
    }
  };

  if (isLoading) {
    return (
      <Card className="border-border/60 bg-card">
        <CardContent className="p-0">
          <LoadingState className="py-8" />
        </CardContent>
      </Card>
    );
  }

  if (!situation) {
    return (
      <Card className="border-border/60 bg-card">
        <CardContent className="flex flex-col items-center justify-center p-8 text-center space-y-3">
          <AlertCircle className="h-8 w-8 text-muted-foreground" />
          <div>
            <h3 className="font-semibold text-sm">Sem dados de situação fiscal</h3>
            <p className="text-xs text-muted-foreground mt-1">
              Este cliente ainda não possui uma consulta e-CAC arquivada.
            </p>
          </div>
          <Button
            size="sm"
            onClick={handleRefresh}
            disabled={refresh.isPending}
            className="flex items-center gap-2"
          >
            <RefreshCw className="h-4 w-4" />
            Consultar Situação Fiscal
          </Button>
        </CardContent>
      </Card>
    );
  }

  const statusGeral = situation.status_geral?.toLowerCase();
  const isRegular = statusGeral === 'regular';
  // Lote N2: status vindos do relatório oficial (SITFIS) pelo SERPRO.
  const semAutorizacao = statusGeral === 'sem_autorizacao';
  const verificarRelatorio = statusGeral === 'verificar_relatorio';
  const rotuloStatus = semAutorizacao
    ? 'Sem procuração'
    : verificarRelatorio
      ? 'Confira o relatório'
      : isRegular
        ? 'Regularizado'
        : 'Pendências Encontradas';
  const textoStatus = semAutorizacao
    ? 'SEM AUTORIZAÇÃO NO E-CAC'
    : verificarRelatorio
      ? 'VER RELATÓRIO DA RECEITA'
      : situation.status_geral?.toUpperCase() || 'NÃO CONSULTADO';

  const baixarRelatorio = async () => {
    try {
      await ecacService.baixarRelatorio(clientId);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível baixar o relatório.'));
    }
  };
  const pendencias = situation.pendencias as string[] | undefined;
  const debitos = situation.debitos as string[] | undefined;

  return (
    <Card className="border-border/60 bg-card">
      {situation.simulated && (
        <div className="px-6 pt-4">
          <SimulationNotice>
            Esta situação fiscal foi gerada por um provedor simulado e não reflete a Receita Federal.
          </SimulationNotice>
        </div>
      )}
      <CardHeader className="flex flex-row items-center justify-between pb-3">
        <CardTitle className="text-sm font-semibold text-muted-foreground">
          Situação Fiscal Federal (e-CAC)
        </CardTitle>
        <Button
          variant="outline"
          size="sm"
          onClick={handleRefresh}
          disabled={refresh.isPending}
          className="flex items-center gap-2 h-8"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refresh.isPending ? 'animate-spin' : ''}`} />
          Atualizar
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center justify-between p-4 rounded-lg bg-muted/10 border border-border/30">
          <div className="flex items-center gap-3">
            {isRegular ? (
              <CheckCircle2 className="h-6 w-6 text-success" />
            ) : (
              <AlertCircle className="h-6 w-6 text-destructive" />
            )}
            <div>
              <p className="text-xs text-muted-foreground">Status Geral CNPJ</p>
              <p className="text-sm font-semibold text-foreground mt-0.5">
                {textoStatus}
              </p>
            </div>
          </div>
          <Badge variant={isRegular ? 'success' : semAutorizacao || verificarRelatorio ? 'warning' : 'error'}>
            {rotuloStatus}
          </Badge>
        </div>

        {situation.aviso && <p className="text-sm text-muted-foreground">{situation.aviso}</p>}

        {situation.tem_relatorio && (
          <Button variant="outline" size="sm" onClick={baixarRelatorio} className="flex items-center gap-2">
            <FileDown className="h-4 w-4" aria-hidden="true" />
            Baixar relatório da Receita (PDF)
          </Button>
        )}

        <div className="grid gap-4 sm:grid-cols-2 text-sm">
          {situation.certidao_status && (
          <div>
            <p className="text-xs text-muted-foreground">Status da Certidão Conjunta (CND)</p>
            <div className="flex items-center gap-2 mt-1">
              <Badge variant={situation.certidao_status === 'ativa' || situation.certidao_status === 'valida' ? 'success' : 'error'}>
                {situation.certidao_status?.toUpperCase() || 'INEXISTENTE'}
              </Badge>
              {situation.certidao_validade && (
                <span className="text-xs text-muted-foreground">
                  Válida até: {new Date(situation.certidao_validade + 'T00:00:00').toLocaleDateString('pt-BR')}
                </span>
              )}
            </div>
          </div>
          )}

          <div>
            <p className="text-xs text-muted-foreground">Última consulta e-CAC</p>
            <p className="text-sm font-medium text-foreground mt-1">
              {new Date(situation.consultado_em).toLocaleString('pt-BR')}
            </p>
          </div>
        </div>

        {/* Debts / Pendencies list */}
        {!isRegular && !semAutorizacao && !situation.tem_relatorio && (
          <div className="space-y-3 border-t border-border/40 pt-3">
            {pendencias && (
              <div>
                <span className="text-xs font-semibold text-destructive block">
                  Declarações Pendentes / Atrasadas
                </span>
                <ul className="list-disc pl-4 text-xs space-y-1 mt-1 text-muted-foreground">
                  {Array.isArray(pendencias) ? (
                    pendencias.map((p, idx) => <li key={idx}>{String(p)}</li>)
                  ) : (
                    <li>{String(pendencias)}</li>
                  )}
                </ul>
              </div>
            )}

            {debitos && (
              <div className="border-t border-border/30 pt-2">
                <span className="text-xs font-semibold text-destructive block">
                  Débitos Fiscais Ativos
                </span>
                <ul className="list-disc pl-4 text-xs space-y-1 mt-1 text-muted-foreground">
                  {Array.isArray(debitos) ? (
                    debitos.map((d, idx) => <li key={idx}>{String(d)}</li>)
                  ) : (
                    <li>{String(debitos)}</li>
                  )}
                </ul>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
