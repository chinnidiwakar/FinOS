// Canonical bank/wallet/biller registry — the single source of truth for every
// institution the UI knows about. Each entry has a stable `id` that doubles as
// the brand-logo asset slug in web/public/banks/<id>.<logo> (extracted from the
// Walnut APK via scripts/extract_walnut_logos.py).
//
// Resolve an institution display string ("HDFC Bank", "Kotak Mahindra Bank", or
// a bare "SBI") to its entry with resolveBank(); render with <BankBadge>. Add a
// bank in ONE place here and logo + fallback badge + matching all update.

export interface BankDef {
  /** canonical identifier — also the logo asset slug under /public/banks */
  id: string;
  /** display name */
  name: string;
  /** extension of the logo asset, if one exists; omit for text-only banks */
  logo?: "svg" | "png";
  /** brand background for the text-fallback badge (logo-less banks only) */
  color?: string;
  /** short label for the text-fallback badge (logo-less banks only) */
  abbr?: string;
  /** extra lowercase substrings that should resolve to this bank */
  aliases?: string[];
}

export const BANKS: BankDef[] = [
  // ── major retail banks (have logos) ──
  { id: "hdfc", name: "HDFC Bank", logo: "svg" },
  { id: "icici", name: "ICICI Bank", logo: "png" },
  { id: "axis", name: "Axis Bank", logo: "png" },
  { id: "kotak", name: "Kotak Mahindra Bank", logo: "svg" },
  { id: "sbi", name: "State Bank of India", logo: "png", aliases: ["state bank"] },
  { id: "yes", name: "Yes Bank", logo: "png" },
  { id: "idfc", name: "IDFC First Bank", logo: "png" },
  { id: "idbi", name: "IDBI Bank", logo: "png" },
  { id: "indusind", name: "IndusInd Bank", logo: "svg" },
  { id: "rbl", name: "RBL Bank", logo: "png" },
  { id: "federal", name: "Federal Bank", logo: "png" },
  { id: "citi", name: "Citibank", logo: "png" },
  { id: "hsbc", name: "HSBC", logo: "svg" },
  { id: "stanc", name: "Standard Chartered", logo: "svg", aliases: ["standard chartered"] },
  { id: "deutsche", name: "Deutsche Bank", logo: "svg" },
  { id: "dbs", name: "DBS Bank", logo: "svg" },
  { id: "amex", name: "American Express", logo: "svg", aliases: ["american express"] },
  // ── public-sector / regional banks (have logos) ──
  { id: "bob", name: "Bank of Baroda", logo: "svg", aliases: ["baroda"] },
  { id: "boi", name: "Bank of India", logo: "svg" },
  { id: "bom", name: "Bank of Maharashtra", logo: "svg", aliases: ["maharashtra"] },
  { id: "pnb", name: "Punjab National Bank", logo: "svg", aliases: ["punjab national"] },
  { id: "canara", name: "Canara Bank", logo: "svg" },
  { id: "union", name: "Union Bank of India", logo: "svg" },
  { id: "central", name: "Central Bank of India", logo: "svg" },
  { id: "indian", name: "Indian Bank", logo: "svg" },
  { id: "iob", name: "Indian Overseas Bank", logo: "png", aliases: ["indian overseas"] },
  { id: "uco", name: "UCO Bank", logo: "svg" },
  { id: "karnataka", name: "Karnataka Bank", logo: "svg" },
  { id: "kvb", name: "Karur Vysya Bank", logo: "png", aliases: ["karur vysya"] },
  { id: "south_indian", name: "South Indian Bank", logo: "svg", aliases: ["south indian"] },
  { id: "saraswat", name: "Saraswat Bank", logo: "svg" },
  { id: "dcb", name: "DCB Bank", logo: "png" },
  { id: "csb", name: "CSB Bank", logo: "png" },
  { id: "cub", name: "City Union Bank", logo: "png", aliases: ["city union"] },
  { id: "tmb", name: "Tamilnad Mercantile Bank", logo: "png", aliases: ["tamilnad"] },
  { id: "allahabad", name: "Allahabad Bank", logo: "svg" },
  { id: "andhra", name: "Andhra Bank", logo: "svg" },
  { id: "corporation", name: "Corporation Bank", logo: "svg" },
  { id: "dena", name: "Dena Bank", logo: "svg" },
  { id: "syndicate", name: "Syndicate Bank", logo: "svg" },
  { id: "vijaya", name: "Vijaya Bank", logo: "svg" },
  { id: "united", name: "United Bank of India", logo: "svg" },
  { id: "obc", name: "Oriental Bank of Commerce", logo: "svg", aliases: ["oriental bank"] },
  { id: "laxmivilas", name: "Lakshmi Vilas Bank", logo: "svg", aliases: ["lakshmi vilas", "laxmi vilas"] },
  { id: "psb", name: "Punjab & Sind Bank", logo: "svg", aliases: ["punjab and sind", "punjab & sind"] },
  // ── wallets / fintech / billers (have logos) ──
  { id: "amazonpay", name: "Amazon Pay", logo: "png", aliases: ["amazon pay"] },
  { id: "phonepe", name: "PhonePe", logo: "svg" },
  { id: "paytm", name: "Paytm", logo: "png" },
  { id: "payzapp", name: "PayZapp", logo: "png" },
  { id: "mobikwik", name: "MobiKwik", logo: "svg" },
  { id: "freecharge", name: "Freecharge", logo: "svg" },
  { id: "lazypay", name: "LazyPay", logo: "svg" },
  { id: "simpl", name: "Simpl", logo: "svg" },
  { id: "zestmoney", name: "ZestMoney", logo: "svg" },
  { id: "sodexo", name: "Sodexo", logo: "png" },
  { id: "zaggle", name: "Zaggle", logo: "png" },
  { id: "sezzle", name: "Sezzle", logo: "svg" },
  { id: "airtel", name: "Airtel", logo: "svg", aliases: ["airtel payments"] },
  { id: "jio_money", name: "Jio Money", logo: "svg", aliases: ["jio money", "jiomoney"] },
  { id: "olamoney", name: "Ola Money", logo: "svg", aliases: ["ola money"] },
  // ── known but logo-less: text-fallback badge ──
  { id: "scapia", name: "Scapia", color: "bg-[#FF5733]", abbr: "SCP" },
  { id: "groww", name: "Groww", color: "bg-[#00D09C]", abbr: "GROW" },
  { id: "zerodha", name: "Zerodha", color: "bg-[#387ED1]", abbr: "ZRDH" },
  { id: "indmoney", name: "INDmoney", color: "bg-[#3C1A78]", abbr: "IND", aliases: ["ind money"] },
  { id: "pluxee", name: "Pluxee", color: "bg-[#0F9B8E]", abbr: "PLX" },
];

// flat [needle, def] list, longest-needle first so "indian overseas" wins over
// "indian" and "amazon pay" over a bare id match.
const MATCHERS: Array<[string, BankDef]> = BANKS.flatMap((b) => {
  const needles = [b.id.replace(/_/g, " "), b.name.toLowerCase(), ...(b.aliases ?? [])];
  return needles.map((n) => [n, b] as [string, BankDef]);
}).sort((a, b) => b[0].length - a[0].length);

/** Resolve an institution display name to its canonical bank, or null. */
export function resolveBank(institution: string | null | undefined): BankDef | null {
  const inst = (institution ?? "").toLowerCase();
  if (!inst) return null;
  for (const [needle, def] of MATCHERS) {
    if (inst.includes(needle)) return def;
  }
  return null;
}

/** Public-path URL of a bank's logo asset, or null if it has none. */
export function bankLogoSrc(def: BankDef | null): string | null {
  return def?.logo ? `/banks/${def.id}.${def.logo}` : null;
}

// shown (in this order) when a picker opens with no query
const POPULAR = ["hdfc", "icici", "axis", "kotak", "sbi", "yes", "idfc", "indusind", "rbl", "amex"];

/**
 * Banks matching `query` for a picker. Empty query → the popular shortlist.
 * Matches name / id / aliases; logo-bearing entries rank first.
 */
export function searchBanks(query: string, limit = 8): BankDef[] {
  const q = query.trim().toLowerCase();
  if (!q) {
    return POPULAR.map((id) => BANKS.find((b) => b.id === id)).filter(
      (b): b is BankDef => Boolean(b),
    );
  }
  const hits = BANKS.filter(
    (b) =>
      b.name.toLowerCase().includes(q) ||
      b.id.replace(/_/g, " ").includes(q) ||
      (b.aliases ?? []).some((a) => a.includes(q)),
  );
  hits.sort((a, b) => Number(Boolean(b.logo)) - Number(Boolean(a.logo)));
  return hits.slice(0, limit);
}
