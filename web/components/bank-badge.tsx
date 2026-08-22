import Image from "next/image";
import { cn } from "@/lib/utils";
import { resolveBank, bankLogoSrc } from "@/lib/banks";

interface Props {
  institution: string | null;
  className?: string;
}

export function BankBadge({ institution, className }: Props) {
  const bank = resolveBank(institution);
  const src = bankLogoSrc(bank);

  if (src) {
    return (
      <span
        className={cn(
          "inline-flex size-5 shrink-0 items-center justify-center overflow-hidden rounded bg-white ring-1 ring-black/5",
          className
        )}
        title={institution ?? undefined}
      >
        <Image
          src={src}
          alt={institution ?? bank!.name}
          width={20}
          height={20}
          className="size-full object-contain"
          unoptimized
        />
      </span>
    );
  }

  // text-fallback badge: registry color/abbr if known, else derived from name
  const bg = bank?.color ?? "bg-slate-500";
  const abbr =
    bank?.abbr ??
    (institution ?? "?")
      .replace(/\b(bank|ltd|limited)\b/gi, "")
      .trim()
      .slice(0, 4)
      .toUpperCase();

  return (
    <span
      className={cn(
        "inline-flex items-center justify-center rounded px-1.5 py-0.5 text-[10px] font-bold tracking-wide leading-none text-white",
        bg,
        className
      )}
    >
      {abbr}
    </span>
  );
}
