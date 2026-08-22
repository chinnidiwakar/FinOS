"use client";
import { cn } from "@/lib/utils";

/**
 * Horizontally scrollable strip of pill filters — single-select. Absorbs the
 * hand-rolled `Tab` strip in spend-client.tsx. API shape (`options`,
 * `selected`, `label`, `onSelect`) deliberately mirrors mobile's
 * `PillFilterRow` so the two "pick one of N" components read as the same
 * concept even though one's React and one's Compose.
 */
export function FilterBar<T extends string>({
  options,
  selected,
  label,
  onSelect,
  className,
}: {
  options: T[];
  selected: T;
  label: (option: T) => string;
  onSelect: (option: T) => void;
  className?: string;
}) {
  return (
    <div className={cn("flex gap-1.5 overflow-x-auto scrollbar-none", className)}>
      {options.map((option) => {
        const active = option === selected;
        return (
          <button
            key={option}
            type="button"
            onClick={() => onSelect(option)}
            className={cn(
              "shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors duration-fast",
              active
                ? "border-transparent bg-primary text-primary-foreground"
                : "border-input bg-background text-foreground hover:bg-accent hover:text-accent-foreground"
            )}
          >
            {label(option)}
          </button>
        );
      })}
    </div>
  );
}
