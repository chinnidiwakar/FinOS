import { CheckCircle2, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export type ConnectionStatus = "connected" | "needs-reconnect" | "not-connected";

const STATUS_CONFIG: Record<ConnectionStatus, { label: string; icon: typeof CheckCircle2; className: string }> = {
  connected: { label: "Connected", icon: CheckCircle2, className: "border-transparent bg-positive text-primary-foreground" },
  "needs-reconnect": { label: "Needs reconnect", icon: XCircle, className: "border-amber-600/40 text-amber-600 bg-transparent" },
  "not-connected": { label: "Not connected", icon: XCircle, className: "border-transparent text-muted-foreground bg-transparent" },
};

/**
 * Status pill for a service connection card — consolidates 3 independently
 * hand-rolled `<Badge>`+icon combos (ConnectionCard's status map,
 * GrowwConnectorCard's/MFCentralConnectorCard's inline green/amber/muted
 * variants in credential-connector-card.tsx) into one place. Mirrors mobile's
 * existing `FinTag` Accent/Warning/Neutral usage for the same 3 states.
 */
export function ConnectionStatusBadge({ status, label, className }: { status: ConnectionStatus; label?: string; className?: string }) {
  const cfg = STATUS_CONFIG[status];
  const Icon = cfg.icon;
  return (
    <Badge variant="outline" className={cn("shrink-0 gap-1 text-xs", cfg.className, className)}>
      <Icon className="h-3 w-3" />
      {label ?? cfg.label}
    </Badge>
  );
}

/**
 * Shared connector-card title row: icon/emoji + name + status badge, right-aligned.
 * Use inside `<CardHeader><CardTitle>` — pairs with `ConnectionStatusBadge`.
 */
export function ConnectorCardHeader({
  icon,
  title,
  status,
  statusLabel,
}: {
  icon: React.ReactNode;
  title: string;
  status: ConnectionStatus;
  statusLabel?: string;
}) {
  return (
    <div className="flex items-center gap-2 text-base font-semibold leading-none tracking-tight">
      {icon}
      {title}
      <ConnectionStatusBadge status={status} label={statusLabel} className="ml-auto" />
    </div>
  );
}
