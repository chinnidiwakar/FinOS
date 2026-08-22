"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { Landmark } from "lucide-react";
import { Input } from "@/components/ui/input";
import { BankBadge } from "@/components/bank-badge";
import { searchBanks, resolveBank, bankLogoSrc, type BankDef } from "@/lib/banks";
import { cn } from "@/lib/utils";

interface Props {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}

/**
 * Institution picker: a free-text input augmented with a logo-bearing dropdown
 * of known banks/wallets and a live logo preview of the current value. Typing
 * arbitrary text is always allowed — the dropdown only assists. Selecting an
 * entry sets the institution to its canonical display name.
 */
export function BankSelect({ id, value, onChange, placeholder }: Props) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);

  const matches = open ? searchBanks(value) : [];
  const previewSrc = bankLogoSrc(resolveBank(value));

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  // keep the highlighted row in range as the list changes
  useEffect(() => setActive(0), [value, open]);

  function choose(bank: BankDef) {
    onChange(bank.name);
    setOpen(false);
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      setOpen(true);
      return;
    }
    if (!open || matches.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => (i + 1) % matches.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (i - 1 + matches.length) % matches.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(matches[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <div ref={wrapRef} className="relative">
      {/* logo-only preview — fixed square so input padding stays consistent;
          a neutral icon stands in until the value resolves to a known logo */}
      <span className="pointer-events-none absolute left-2.5 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center">
        {previewSrc ? (
          <Image
            src={previewSrc}
            alt=""
            width={20}
            height={20}
            unoptimized
            className="size-full object-contain"
          />
        ) : (
          <Landmark className="size-4 text-muted-foreground/60" strokeWidth={1.75} />
        )}
      </span>
      <Input
        id={id}
        className="pl-10"
        placeholder={placeholder}
        value={value}
        autoComplete="off"
        role="combobox"
        aria-expanded={open}
        onChange={(e) => {
          onChange(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
      />

      {open && matches.length > 0 && (
        <ul
          role="listbox"
          className="absolute z-50 mt-1 max-h-64 w-full overflow-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md"
        >
          {!value.trim() && (
            <li className="px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              Popular
            </li>
          )}
          {matches.map((bank, i) => (
            <li
              key={bank.id}
              role="option"
              aria-selected={i === active}
              // onMouseDown (not click) so selection fires before input blur
              onMouseDown={(e) => {
                e.preventDefault();
                choose(bank);
              }}
              onMouseEnter={() => setActive(i)}
              className={cn(
                "flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-sm",
                i === active && "bg-accent text-accent-foreground",
              )}
            >
              <BankBadge institution={bank.name} />
              <span className="truncate">{bank.name}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
