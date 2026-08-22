import { CreditCard, Zap, Flame, Wifi, Smartphone, Repeat, Receipt, type LucideIcon } from "lucide-react";
import type { Bill, BillCategory } from "@/lib/api";

export const BILL_CATEGORIES: { value: BillCategory; label: string; icon: LucideIcon }[] = [
  { value: "credit_card", label: "Credit Cards", icon: CreditCard },
  { value: "electricity", label: "Electricity", icon: Zap },
  { value: "gas", label: "Gas", icon: Flame },
  { value: "wifi", label: "Internet", icon: Wifi },
  { value: "mobile", label: "Mobile", icon: Smartphone },
  { value: "subscription", label: "Subscriptions", icon: Repeat },
  { value: "other", label: "Other", icon: Receipt },
];

const _BY_VALUE = new Map(BILL_CATEGORIES.map(c => [c.value, c]));

/**
 * Resolve a bill to a known category, falling back gracefully for rows
 * predating the category column (or a source that doesn't set one):
 * cc_statement/subscription kinds map onto their obvious category, anything
 * else falls into "other" rather than being silently dropped from the page.
 */
export function categoryOf(bill: Bill): BillCategory {
  if (bill.category && _BY_VALUE.has(bill.category as BillCategory)) {
    return bill.category as BillCategory;
  }
  if (bill.kind === "cc_statement") return "credit_card";
  if (bill.kind === "subscription") return "subscription";
  return "other";
}

export function categoryMeta(category: BillCategory) {
  return _BY_VALUE.get(category) ?? _BY_VALUE.get("other")!;
}
