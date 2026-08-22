import type { LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * "Nothing here" state for an empty list — every page previously hand-rolled
 * its own version of this ad hoc. Mirrors mobile's `FinEmptyState`.
 */
export function EmptyState({
  icon: Icon,
  message,
  actionLabel,
  onAction,
  className,
}: {
  icon?: LucideIcon;
  message: string;
  actionLabel?: string;
  onAction?: () => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 p-8 text-center", className)}>
      {Icon && <Icon className="h-8 w-8 text-muted-foreground" />}
      <p className="text-sm text-muted-foreground">{message}</p>
      {actionLabel && onAction && (
        <Button variant="outline" size="sm" onClick={onAction}>
          {actionLabel}
        </Button>
      )}
    </div>
  );
}
