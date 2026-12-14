import { useState } from 'react';
import { BarChart3, History, MessageSquare, Percent, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';
import { CalculatorSimulator } from './CalculatorSimulator';
import { FatorRCalculator } from './FatorRCalculator';
import { FiscalChat } from './FiscalChat';
import { SimulationHistory } from './SimulationHistory';

interface Props {
  userPlan?: 'FREE' | 'INTERMEDIARIO' | 'PREMIUM';
}

type TabId = 'simulator' | 'fator-r' | 'chat' | 'history';

const TABS: { id: TabId; label: string; icon: LucideIcon }[] = [
  { id: 'simulator', label: 'Simulador', icon: BarChart3 },
  { id: 'fator-r', label: 'Fator R / DAS', icon: Percent },
  { id: 'chat', label: 'Chat com IA', icon: MessageSquare },
  { id: 'history', label: 'Histórico', icon: History },
];

/** Abas da Calculadora e IA. O título da tela fica no PageHeader (CAL-01). */
export function FiscalCalculatorSection({ userPlan = 'FREE' }: Props = {}) {
  const [activeTab, setActiveTab] = useState<TabId>('simulator');

  return (
    <section className="w-full text-foreground" aria-label="Calculadora e IA">
      <div className="overflow-hidden rounded-lg border border-border bg-card text-card-foreground">
        <div className="flex flex-wrap border-b border-border" role="tablist" aria-label="Ferramentas da calculadora">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              onClick={() => setActiveTab(id)}
              className={cn(
                'flex min-w-[50%] flex-1 items-center justify-center gap-2 px-4 py-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:min-w-0',
                activeTab === id
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground',
              )}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {label}
            </button>
          ))}
        </div>

        <div className="p-4 md:p-6">
          {activeTab === 'simulator' && <CalculatorSimulator userPlan={userPlan} />}
          {activeTab === 'fator-r' && <FatorRCalculator />}
          {activeTab === 'chat' && <FiscalChat userPlan={userPlan} />}
          {activeTab === 'history' && <SimulationHistory userPlan={userPlan} />}
        </div>
      </div>
    </section>
  );
}
