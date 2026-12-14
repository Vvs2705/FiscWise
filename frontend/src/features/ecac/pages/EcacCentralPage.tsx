import { Link } from 'react-router-dom';
import { SimulationNotice } from '@/components/ui/OperationalStates';
import { PageHeader } from '@/components/ui/PageHeader';
import { FiscalSituationPage } from './FiscalSituationPage';
import { ShieldCheck, ClipboardList, ArrowRight } from 'lucide-react';

export function EcacCentralPage() {
  return (
    <div className="space-y-6">
      <SimulationNotice>
        A consulta à Receita Federal ainda não está conectada. Situação fiscal, certidões e pendências
        exibidas aqui são dados simulados e não valem como consulta oficial.
      </SimulationNotice>
      <PageHeader
        title="Central e-CAC"
        subtitle="Situação fiscal federal dos clientes, em um só lugar."
        icon={<ShieldCheck className="h-5 w-5" aria-hidden="true" />}
        actions={
          // Procurações ficam numa tela só (/procuracoes): cadastro, renovação e vencimentos.
          <Link
            to="/procuracoes"
            className="inline-flex h-9 items-center gap-2 rounded-md border border-input bg-card px-3 text-sm font-medium text-foreground transition-colors duration-150 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            <ClipboardList className="h-4 w-4" aria-hidden="true" />
            Procurações
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        }
      />

      <FiscalSituationPage />
    </div>
  );
}
export default EcacCentralPage;
