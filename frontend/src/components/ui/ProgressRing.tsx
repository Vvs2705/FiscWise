import { HTMLAttributes } from 'react';
import { cn } from '@/lib/utils';

interface ProgressRingProps extends HTMLAttributes<HTMLDivElement> {
  score: number;
  size?: number;
  strokeWidth?: number;
  showText?: boolean;
}

export function ProgressRing({
  score,
  size = 64,
  strokeWidth = 4,
  showText = true,
  className,
  ...props
}: ProgressRingProps) {
  const radius = (size - strokeWidth) / 2;
  const circumference = radius * 2 * Math.PI;
  const offset = circumference - (score / 100) * circumference;

  const ringColor =
    score >= 90
      ? 'text-success'
      : score >= 75
      ? 'text-info'
      : score >= 55
      ? 'text-warning'
      : 'text-destructive';

  const ringBgColor =
    score >= 90
      ? 'bg-success/10'
      : score >= 75
      ? 'bg-info/10'
      : score >= 55
      ? 'bg-warning/10'
      : 'bg-destructive/10';

  return (
    <div
      className={cn('relative flex items-center justify-center flex-shrink-0', className)}
      style={{ width: size, height: size }}
      {...props}
    >
      <svg className="w-full h-full transform -rotate-90" viewBox={`0 0 ${size} ${size}`}>
        {/* Background track */}
        <circle
          className="text-muted"
          strokeWidth={strokeWidth}
          stroke="currentColor"
          fill="none"
          r={radius}
          cx={size / 2}
          cy={size / 2}
        />
        {/* Animated progressive ring */}
        <circle
          className={ringColor}
          strokeWidth={strokeWidth}
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          strokeLinecap="round"
          stroke="currentColor"
          fill="none"
          r={radius}
          cx={size / 2}
          cy={size / 2}
        />
      </svg>
      {showText && (
        <div className={cn('absolute inset-0 flex items-center justify-center font-semibold tabular-nums text-foreground rounded-full', size < 44 ? 'text-xs' : 'text-sm', ringBgColor)}>
          {score}
        </div>
      )}
    </div>
  );
}
