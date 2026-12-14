import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useGuides, useCreateGuide } from '../hooks/useGuias';
import { GuiaStatusBadge } from '../components/GuiaStatusBadge';
import { PendingReceiptAlert } from '../components/PendingReceiptAlert';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/ui/Dialog';
import { FormField } from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { SkeletonTable } from '@/components/ui/LoadingSkeleton';
import { PageHeader } from '@/components/ui/PageHeader';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableNumericCell, TableRow } from '@/components/ui/Table';
import { Plus, Eye, Receipt } from 'lucide-react';
import { useClients } from '@/lib/hooks/useOperations';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { getApiErrorMessage } from '@/lib/api';
import { toLocalISODate } from '@/lib/dates';
import { Money } from '@/components/ui/Money';
import { maskBRLInput, parseBRL } from '@/lib/format';

/** Estado aceito via navigate('/guias', { state }) para abrir "Registrar guia" pré-preenchida. */
export interface GuiasLocationState {
  openCreate?: boolean;
  prefill?: {
    client_id?: string;
    tipo?: FormValues['tipo'];
    valor?: number;
    vencimento?: string;
  };
}

type FormValues = {
  client_id: string;
  tipo: 'DAS' | 'DARF' | 'GPS' | 'ISS' | 'outro';
  competencia: string;
  valor: string;
  vencimento: string;
};

export function GuiasListPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [openModal, setOpenModal] = useState(false);
  const [selectedClient, setSelectedClient] = useState('');
  const [selectedStatus, setSelectedStatus] = useState('');
  
  const { data: clients } = useClients();
  const {
    data: guides,
    isLoading: guidesLoading,
    isError: guidesError,
    refetch,
  } = useGuides({
    client_id: selectedClient || undefined,
    status: selectedStatus || undefined,
  });

  const createGuide = useCreateGuide();

  const {
    register,
    handleSubmit,
    reset,
    formState: { isSubmitting },
  } = useForm<FormValues>({
    defaultValues: {
      client_id: '',
      tipo: 'DAS',
      competencia: toLocalISODate(new Date()),
      valor: '',
      vencimento: toLocalISODate(new Date()),
    },
  });

  // Vindo do cockpit do cliente ("Emitir Guia") ou do menu de comandos.
  useEffect(() => {
    const state = location.state as GuiasLocationState | null;
    if (!state?.openCreate) return;
    const today = toLocalISODate(new Date());
    reset({
      client_id: state.prefill?.client_id ?? '',
      tipo: state.prefill?.tipo ?? 'outro',
      competencia: today,
      valor: state.prefill?.valor ? maskBRLInput(state.prefill.valor) : '',
      vencimento: state.prefill?.vencimento ?? today,
    });
    setOpenModal(true);
    navigate(location.pathname, { replace: true, state: null });
  }, [location.state, location.pathname, navigate, reset]);

  const onSubmit = async (data: FormValues) => {
    try {
      const parsedVal = parseBRL(data.valor);
      if (!parsedVal || parsedVal <= 0) {
        toast.error('Informe um valor válido para a guia.');
        return;
      }
      await createGuide.mutateAsync({
        client_id: data.client_id,
        tipo: data.tipo,
        competencia: data.competencia,
        valor: parsedVal,
        vencimento: data.vencimento,
      });
      toast.success('Guia cadastrada com sucesso!');
      setOpenModal(false);
      reset();
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Erro ao cadastrar guia de imposto.'));
    }
  };

  const hasFilters = selectedClient !== '' || selectedStatus !== '';
  const clearFilters = () => {
    setSelectedClient('');
    setSelectedStatus('');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Guias e pagamentos"
        subtitle="Acompanhe guias de DAS, DARF, GPS e tributos municipais e anexe os comprovantes."
        actions={
          <Button size="sm" onClick={() => setOpenModal(true)}>
            <Plus className="h-4 w-4" aria-hidden="true" />
            Registrar guia
          </Button>
        }
      />

      <PendingReceiptAlert />

      {/* Filtros com rótulo ligado ao campo (GUI-02) */}
      <div className="grid gap-4 sm:grid-cols-2 lg:max-w-xl">
        <FormField label="Cliente" htmlFor="guias-filtro-cliente">
          <Select
            id="guias-filtro-cliente"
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
        <FormField label="Status" htmlFor="guias-filtro-status">
          <Select
            id="guias-filtro-status"
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
          >
            <option value="">Todos os status</option>
            <option value="pendente">Pendente</option>
            <option value="enviada">Enviada</option>
            <option value="paga">Paga</option>
            <option value="atrasada">Atrasada</option>
          </Select>
        </FormField>
      </div>

      {/* Carregando, erro, vazio e conteúdo (GUI-01) */}
      {guidesLoading ? (
        <SkeletonTable rows={5} cols={6} />
      ) : guidesError ? (
        <ErrorState message="Não foi possível carregar as guias." onRetry={() => refetch()} />
      ) : !guides || guides.length === 0 ? (
        hasFilters ? (
          <EmptyState
            variant="card"
            icon={Receipt}
            title="Nenhuma guia com esses filtros"
            description="Troque o cliente ou o status para ver outras guias."
            action={
              <Button variant="outline" onClick={clearFilters}>
                Limpar filtros
              </Button>
            }
          />
        ) : (
          <EmptyState
            variant="card"
            icon={Receipt}
            title="Nenhuma guia cadastrada"
            description="Registre as guias de imposto dos clientes para acompanhar vencimento e comprovante."
            action={{ label: 'Registrar guia', onClick: () => setOpenModal(true) }}
          />
        )
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Tipo</TableHead>
              <TableHead>Cliente</TableHead>
              <TableHead className="text-right">Valor</TableHead>
              <TableHead>Competência</TableHead>
              <TableHead>Vencimento</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Ações</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {guides.map((g) => {
              const clientName = clients?.find((c) => c.id === g.client_id)?.name || 'Cliente';
              return (
                <TableRow key={g.id}>
                  <TableCell className="font-medium">{g.tipo}</TableCell>
                  <TableCell>{clientName}</TableCell>
                  <TableNumericCell>
                    <Money value={g.valor} />
                  </TableNumericCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(g.competencia + 'T00:00:00').toLocaleDateString('pt-BR', { month: '2-digit', year: 'numeric' })}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(g.vencimento + 'T00:00:00').toLocaleDateString('pt-BR')}
                  </TableCell>
                  <TableCell>
                    <GuiaStatusBadge status={g.status || 'pendente'} />
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => navigate(`/guias/${g.id}`)}
                      aria-label={`Ver guia ${g.tipo} de ${clientName}`}
                    >
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}

      {/* Register Guide Modal */}
      <Dialog
        open={openModal}
        onClose={() => setOpenModal(false)}
        title="Registrar guia de imposto"
      >
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <FormField label="Cliente" htmlFor="client_id">
            <Select id="client_id" {...register('client_id')} required>
              <option value="">Selecione o cliente...</option>
              {clients?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </FormField>

          <FormField label="Tipo do imposto" htmlFor="tipo">
            <Select id="tipo" {...register('tipo')}>
              <option value="DAS">DAS (Simples Nacional)</option>
              <option value="DARF">DARF (IRPJ/CSLL/PIS/COFINS)</option>
              <option value="GPS">GPS (INSS)</option>
              <option value="ISS">ISS Municipal</option>
              <option value="outro">Outro tributo</option>
            </Select>
          </FormField>

          <div className="grid grid-cols-2 gap-4">
            <FormField label="Competência (mês)" htmlFor="competencia">
              <Input type="date" id="competencia" {...register('competencia')} />
            </FormField>

            <FormField label="Vencimento" htmlFor="vencimento">
              <Input type="date" id="vencimento" {...register('vencimento')} />
            </FormField>
          </div>

          <FormField label="Valor da guia (R$)" htmlFor="valor">
            <Input
              type="text"
              id="valor"
              placeholder="0,00"
              {...register('valor', {
                onChange: (e) => {
                  e.target.value = maskBRLInput(e.target.value);
                },
              })}
              required
            />
          </FormField>

          <div className="flex justify-end gap-3 pt-2">
            <Button type="button" variant="outline" onClick={() => setOpenModal(false)}>
              Cancelar
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? 'Salvando...' : 'Salvar guia'}
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}
export default GuiasListPage;
