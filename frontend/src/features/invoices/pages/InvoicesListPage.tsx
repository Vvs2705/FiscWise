import { useState } from 'react';
import { SimulationNotice } from '@/components/ui/OperationalStates';
import { useNavigate } from 'react-router-dom';
import { useInvoices, useIssuers } from '../hooks/useInvoices';
import { InvoiceStatusBadge } from '../components/InvoiceStatusBadge';
import { IssuerProfileForm } from '../components/IssuerProfileForm';
import { EmissoresEmissao } from '../components/EmissoresEmissao';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonTable } from '@/components/ui/LoadingSkeleton';
import { PageHeader } from '@/components/ui/PageHeader';
import { FormField } from '@/components/ui/FormField';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableNumericCell, TableRow } from '@/components/ui/Table';
import { 
  Plus, 
  Settings, 
  FileText, 
  Download, 
  Eye,
  DollarSign,
  AlertCircle,
  FileCheck
} from 'lucide-react';
import { useClients } from '@/lib/hooks/useOperations';
import { downloadErrorMessage, invoicesService } from '../services/invoices.service';
import { toast } from 'sonner';
import { Money } from '@/components/ui/Money';

export function InvoicesListPage() {
  const navigate = useNavigate();
  const [selectedClient, setSelectedClient] = useState('');
  const [selectedStatus, setSelectedStatus] = useState('');
  const [openIssuerModal, setOpenIssuerModal] = useState(false);

  const { data: clients } = useClients();
  const { data: issuers, isLoading: issuersLoading } = useIssuers();
  
  const {
    data: invoices,
    isLoading: invoicesLoading,
    isError: invoicesError,
    refetch,
  } = useInvoices({
    client_id: selectedClient || undefined,
    status: selectedStatus || undefined,
  });

  const handleDownloadPdf = async (id: string, numero?: string) => {
    try {
      await invoicesService.downloadPdf(id, numero);
    } catch (err) {
      toast.error(await downloadErrorMessage(err, 'Erro ao baixar o PDF'));
    }
  };

  const handleDownloadXml = async (id: string, numero?: string) => {
    try {
      await invoicesService.downloadXml(id, numero);
    } catch (err) {
      toast.error(await downloadErrorMessage(err, 'Erro ao baixar o XML'));
    }
  };

  const totalInvoicesValue = invoices?.reduce((acc, inv) => acc + inv.valor_servico, 0) || 0;
  const issuedCount = invoices?.filter(inv => inv.status === 'issued').length || 0;
  const draftCount = invoices?.filter(inv => inv.status === 'draft').length || 0;

  const hasIssuer = !!issuers && issuers.length > 0;
  const hasFilters = selectedClient !== '' || selectedStatus !== '';
  const clearFilters = () => {
    setSelectedClient('');
    setSelectedStatus('');
  };

  return (
    <div className="space-y-6">
      <SimulationNotice>
        Notas só têm validade fiscal quando o emissor está com a emissão liberada (certificado A1 conferido e
        teste aprovado em "Como emitir"). Antes disso, as notas "emitidas" aqui são simuladas.
      </SimulationNotice>
      <PageHeader
        title="Notas fiscais"
        subtitle="Emita e acompanhe as NFS-e do padrão nacional."
        actions={
          <>
            <Button variant="outline" size="sm" onClick={() => setOpenIssuerModal(true)}>
              <Settings className="h-4 w-4" aria-hidden="true" />
              Configurar emissor
            </Button>
            <Button size="sm" onClick={() => navigate('/notas-fiscais/nova')}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              Nova NFS-e
            </Button>
          </>
        }
      />

      {/* Summary stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <Card className="border-border/60 bg-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2 space-y-0">
            <CardTitle className="text-xs font-semibold text-muted-foreground">
              Total faturado (NFS-e)
            </CardTitle>
            <DollarSign className="h-4 w-4 text-success" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-semibold text-foreground">
              <Money value={totalInvoicesValue} />
            </p>
            <p className="text-[10px] text-muted-foreground mt-1">
              Soma total dos serviços de todas as notas
            </p>
          </CardContent>
        </Card>

        <Card className="border-border/60 bg-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2 space-y-0">
            <CardTitle className="text-xs font-semibold text-muted-foreground">
              Notas emitidas
            </CardTitle>
            <FileCheck className="h-4 w-4 text-info" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-semibold text-foreground">{issuedCount}</p>
            <p className="text-[10px] text-muted-foreground mt-1">
              Notas autorizadas pela prefeitura ou pela Receita
            </p>
          </CardContent>
        </Card>

        <Card className="border-border/60 bg-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2 space-y-0">
            <CardTitle className="text-xs font-semibold text-muted-foreground">
              Rascunhos pendentes
            </CardTitle>
            <AlertCircle className="h-4 w-4 text-warning" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-semibold text-foreground">{draftCount}</p>
            <p className="text-[10px] text-muted-foreground mt-1">
              Rascunhos aguardando revisão e transmissão
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Filtros com rótulo ligado ao campo (GUI-02) */}
      <div className="grid gap-4 sm:grid-cols-2 lg:max-w-xl">
        <FormField label="Cliente" htmlFor="notas-filtro-cliente">
          <Select
            id="notas-filtro-cliente"
            value={selectedClient}
            onChange={(e) => setSelectedClient(e.target.value)}
          >
            <option value="">Todos os clientes</option>
            {clients?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Status" htmlFor="notas-filtro-status">
          <Select
            id="notas-filtro-status"
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
          >
            <option value="">Todos os status</option>
            <option value="draft">Rascunho</option>
            <option value="processing">Processando</option>
            <option value="issued">Emitida</option>
            <option value="cancelled">Cancelada</option>
            <option value="rejected">Rejeitada</option>
          </Select>
        </FormField>
      </div>

      {hasIssuer && issuers && <EmissoresEmissao issuers={issuers} />}

      {/* Invoices List table */}
      {!issuersLoading && !hasIssuer && (
        <Card className="border-warning/20 bg-warning/5 text-warning dark:text-warning">
          <CardContent className="flex flex-col items-center justify-center p-8 text-center space-y-3">
            <AlertCircle className="h-8 w-8 text-warning" aria-hidden="true" />
            <div>
              <h3 className="font-semibold text-sm">Nenhum emissor configurado</h3>
              <p className="text-xs text-muted-foreground max-w-md mt-1">
                Você precisa configurar o CNPJ e perfil fiscal da sua firma contábil antes de criar rascunhos de notas fiscais.
              </p>
            </div>
            <Button size="sm" onClick={() => setOpenIssuerModal(true)}>
              Configurar agora
            </Button>
          </CardContent>
        </Card>
      )}

      {/* Carregando, erro, vazio e conteúdo (GUI-01) */}
      {issuersLoading || invoicesLoading ? (
        <SkeletonTable rows={5} cols={6} />
      ) : invoicesError ? (
        <ErrorState message="Não foi possível carregar as notas fiscais." onRetry={() => refetch()} />
      ) : hasIssuer && (!invoices || invoices.length === 0) ? (
        hasFilters ? (
          <EmptyState
            variant="card"
            icon={FileText}
            title="Nenhuma nota com esses filtros"
            description="Troque o cliente ou o status para ver outras notas."
            action={
              <Button variant="outline" onClick={clearFilters}>
                Limpar filtros
              </Button>
            }
          />
        ) : (
          <EmptyState
            variant="card"
            icon={FileText}
            title="Nenhuma nota fiscal ainda"
            description="Crie a primeira NFS-e. Ela fica como rascunho até você transmitir."
            action={{ label: 'Nova NFS-e', onClick: () => navigate('/notas-fiscais/nova') }}
          />
        )
      ) : hasIssuer ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Número / série</TableHead>
              <TableHead>Tomador</TableHead>
              <TableHead className="text-right">Valor do serviço</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Emitida em</TableHead>
              <TableHead className="text-right">Ações</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {invoices?.map((inv) => {
              const rotulo = inv.numero ? `nota ${inv.numero}` : `rascunho de ${inv.tomador_nome}`;
              return (
                <TableRow key={inv.id}>
                  <TableCell className="font-medium">
                    {inv.numero ? `${inv.numero} - Série ${inv.serie || '1'}` : 'Rascunho'}
                  </TableCell>
                  <TableCell>
                    <p className="font-medium">{inv.tomador_nome}</p>
                    <p className="font-mono text-xs text-muted-foreground">{inv.tomador_cpf_cnpj}</p>
                  </TableCell>
                  <TableNumericCell>
                    <Money value={inv.valor_servico} />
                  </TableNumericCell>
                  <TableCell>
                    <InvoiceStatusBadge status={inv.status} issuedAt={inv.issued_at ?? null} />
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {inv.issued_at ? new Date(inv.issued_at).toLocaleDateString('pt-BR') : '—'}
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => navigate(`/notas-fiscais/${inv.id}`)}
                        aria-label={`Ver ${rotulo}`}
                      >
                        <Eye className="h-4 w-4" aria-hidden="true" />
                      </Button>
                      {inv.status === 'issued' && (
                        <>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDownloadPdf(inv.id, inv.numero)}
                            title="Baixar PDF"
                            aria-label={`Baixar PDF da ${rotulo}`}
                          >
                            <FileText className="h-4 w-4" aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDownloadXml(inv.id, inv.numero)}
                            title="Baixar XML"
                            aria-label={`Baixar XML da ${rotulo}`}
                          >
                            <Download className="h-4 w-4" aria-hidden="true" />
                          </Button>
                        </>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : null}

      <Dialog
        open={openIssuerModal}
        onClose={() => setOpenIssuerModal(false)}
        title="Perfil fiscal do emissor"
      >
        <IssuerProfileForm onSuccess={() => setOpenIssuerModal(false)} />
      </Dialog>
    </div>
  );
}
export default InvoicesListPage;
