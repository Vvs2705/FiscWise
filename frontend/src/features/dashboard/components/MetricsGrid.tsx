import { Calendar, Users, FileText, Receipt } from 'lucide-react';

interface Metric {
  id: string;
  label: string;
  value: number;
  detail: string;
  icon: 'calendar' | 'users' | 'document' | 'receipt';
}

interface MetricsGridProps {
  metrics: Metric[];
}

const iconMap = {
  calendar: Calendar,
  users: Users,
  document: FileText,
  receipt: Receipt,
};

export function MetricsGrid({ metrics }: MetricsGridProps) {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {metrics.map((metric) => {
        const Icon = iconMap[metric.icon];
        return (
          <div
            key={metric.id}
            className="rounded-lg border border-border bg-card shadow-sm px-5 py-5"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-medium text-muted-foreground">{metric.label}</p>
                <p className="mt-3 font-mono text-3xl font-medium tabular-nums tracking-tight text-foreground">
                  {metric.value}
                </p>
                <p className="mt-2 text-sm text-muted-foreground">{metric.detail}</p>
              </div>
              <div className="rounded-lg border border-border bg-muted p-3 text-primary">
                <Icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
