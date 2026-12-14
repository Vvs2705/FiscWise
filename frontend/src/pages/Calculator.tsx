import { useEffect, useState } from 'react';
import { Lightbulb } from 'lucide-react';
import { FiscalCalculatorSection } from '../components/FiscalCalculatorSection';
import { fetchTenant } from '../lib/auth';
import { normalizeCalculatorPlan } from '../lib/fiscwise-calculator-api';
import type { CalculatorPlan } from '../lib/types/calculator';
import { useSubscriptionUsage } from '@/lib/hooks/useSubscription';
import { PageHeader } from '@/components/ui/PageHeader';
import { Badge } from '@/components/ui/Badge';
import { LoadingState } from '@/components/ui/OperationalStates';

export function CalculatorPage() {
  const [userPlan, setUserPlan] = useState<CalculatorPlan>('FREE');
  const [loading, setLoading] = useState(true);
  // IA-02: o nome do plano vem do uso (usage.plan_name); Enterprise não vira "Premium".
  const { data: usage } = useSubscriptionUsage();

  useEffect(() => {
    fetchTenant()
      // /auth/tenant devolve plan_slug já como plano efetivo (resolve_tenant_plan:
      // assinatura suspensa/trial vencido → free, override de superuser → premium).
      .then((tenant) => setUserPlan(normalizeCalculatorPlan(tenant.plan_slug)))
      .catch(() => setUserPlan('FREE'))
      .finally(() => setLoading(false));
  }, []);

  const planLabel =
    userPlan === 'FREE'
      ? 'Sem plano ativo'
      : `Plano ${usage?.plan_name ?? (userPlan === 'INTERMEDIARIO' ? 'Intermediário' : 'Premium')}`;

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader
        title="Calculadora e IA"
        subtitle="Simule regimes tributários, calcule o Fator R e tire dúvidas com o assistente fiscal."
        actions={
          !loading && <Badge variant={userPlan === 'FREE' ? 'neutral' : 'primary'}>{planLabel}</Badge>
        }
      />

      {loading ? <LoadingState message="Carregando a calculadora..." /> : <FiscalCalculatorSection userPlan={userPlan} />}

      <div className="flex items-start gap-3 rounded-lg border border-border bg-card px-4 py-3 text-sm">
        <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
        <p className="text-muted-foreground">
          Quanto mais detalhes você informar, mais útil fica a comparação. O resultado é uma simulação:
          confira com a legislação antes de mudar o regime do cliente.{' '}
          {userPlan === 'FREE' && !loading && (
            <span className="font-medium text-foreground">
              Assine o Intermediário ou o Premium para usar o chat com IA.
            </span>
          )}
        </p>
      </div>
    </div>
  );
}

export default CalculatorPage;
