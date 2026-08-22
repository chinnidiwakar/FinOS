import Link from "next/link";
import { getServerMe } from "@/lib/api/server";
import { Button } from "@/components/ui/button";
import { DemoLoginButton } from "@/components/demo-login-button";
import { CopyField } from "@/components/copy-field";
import { DEMO_EMAIL, DEMO_PASSWORD } from "@/lib/demo";
import {
  Landmark, Mail, MessageSquareText, Sparkles, Scale,
  Repeat, PiggyBank, Github, Check, LineChart, Wallet,
  Building2, PenLine,
} from "lucide-react";

export const dynamic = "force-dynamic";

const FEATURES: { icon: typeof Landmark; title: string; body: string }[] = [
  {
    icon: MessageSquareText,
    title: "SMS + email ingestion",
    body: "Bank SMS alerts and statement emails (Gmail) are parsed automatically the moment they arrive — no manual entry.",
  },
  {
    icon: Mail,
    title: "Statement parsing, every bank",
    body: "Upload PDF/CSV/XLSX statements from HDFC, Axis, Kotak, Scapia and more — a parser per bank handles each format and password scheme.",
  },
  {
    icon: Sparkles,
    title: "Auto-categorization",
    body: "Rule engine + an LLM fallback categorize every transaction, looping until nothing's left uncategorized — while your manual overrides are never touched.",
  },
  {
    icon: Repeat,
    title: "Recurring & bills detection",
    body: "Subscriptions, EMIs and card statements are detected from transaction patterns and tracked to due dates automatically.",
  },
  {
    icon: PiggyBank,
    title: "Net worth, every asset class",
    body: "Banks, credit cards, stocks, mutual funds, US stocks, PPF, NPS, EPF and gold — one number, one trend line.",
  },
  {
    icon: Scale,
    title: "Real reconciliation",
    body: "A dedicated tool bridges your tracked numbers against actual bank statements and flags gaps — not just a spend chart that hopes it's right.",
  },
];

const DIFFERENTIATORS: { title: string; body: string }[] = [
  {
    title: "Multi-source, not single-source",
    body: "Most Indian expense apps read SMS only. FinOS merges SMS, email statements, and manual uploads for the same account, deduplicating across all three — so a transaction is never double-counted just because it showed up twice.",
  },
  {
    title: "Self-hosted, not ad-funded",
    body: "It runs on its own VPS, not a shared multi-tenant SaaS. Your bank details never sit in a third party's growth-analytics pipeline.",
  },
  {
    title: "Your categorization is sacred",
    body: "Once you correct a category by hand, automation never overwrites it again — a rule that's enforced in code, not just a UI convention.",
  },
  {
    title: "Built for India's fragmented stack",
    body: "One account can span Axis, HDFC, Kotak, Scapia, Groww, Zerodha, IndMoney, PPF, NPS and EPF. FinOS treats that as the normal case, not an edge case.",
  },
];

const STATEMENT_PARSERS: { bank: string; coverage: string; formats: string[] }[] = [
  { bank: "HDFC Bank", coverage: "Credit card · Savings · Combined statement", formats: ["PDF", "CSV", "TXT"] },
  { bank: "Axis Bank", coverage: "Credit card · Savings · Relationship statement", formats: ["PDF", "CSV", "XLSX"] },
  { bank: "ICICI Bank", coverage: "Credit card", formats: ["PDF"] },
  { bank: "Kotak Mahindra Bank", coverage: "Savings", formats: ["PDF"] },
  { bank: "State Bank of India", coverage: "Savings", formats: ["PDF"] },
  { bank: "UCO Bank", coverage: "Savings", formats: ["PDF"] },
];

const INGESTION_CHANNELS: { icon: typeof Landmark; title: string; body: string }[] = [
  {
    icon: MessageSquareText,
    title: "SMS",
    body: "Bank alerts parsed the instant they land — dedicated rule sets for HDFC, Axis and Kotak, generic UPI/debit/credit pattern matching for the rest. Held as provisional until an email or statement confirms it.",
  },
  {
    icon: Mail,
    title: "Email (Gmail)",
    body: "Connect once — statement and bill emails are detected, downloaded and parsed automatically. No forwarding, no manual download-then-upload.",
  },
];

const INVESTMENT_CONNECTORS: { icon: typeof Landmark; title: string; body: string }[] = [
  { icon: LineChart, title: "Groww", body: "Equities & ETFs, synced daily after market close." },
  { icon: Wallet, title: "MFCentral", body: "Mutual fund holdings via an authenticated session, token-refreshed automatically." },
  { icon: Building2, title: "IndMoney", body: "US stocks, NPS and PPF holdings, synced via IndMoney's own MCP integration." },
  { icon: PenLine, title: "Manual & passbook upload", body: "Gold, EPF and anything with no live feed — plus an HDFC PPF passbook PDF to backfill balance history." },
];

const ROADMAP: { phase: string; title: string; status: "Shipped" | "In progress" | "Planned"; body: string }[] = [
  {
    phase: "v1",
    title: "Spend Visibility",
    status: "Shipped",
    body: "Ingestion (SMS, email, statements), categorization, transactions, spend analysis, bills.",
  },
  {
    phase: "v2",
    title: "Net Worth & Investments",
    status: "Shipped",
    body: "Holdings across every asset class, valuation trends, net-worth breakdown, bank reconciliation.",
  },
  {
    phase: "v3",
    title: "FinOS Agents",
    status: "Planned",
    body: "Natural-language SQL queries, a spending-leak detector, goal tracking, and a monthly financial-advisor summary.",
  },
  {
    phase: "v4",
    title: "Mobile — Kotlin Multiplatform",
    status: "In progress",
    body: "Native Android is live; a shared Compose Multiplatform core is being extended to iOS.",
  },
];

const statusClass: Record<string, string> = {
  Shipped: "bg-accent text-accent-foreground",
  "In progress": "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-400",
  Planned: "bg-muted text-muted-foreground",
};

/** Small-caps section label with a short brand rule — the editorial "kicker". */
function Kicker({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.2em] text-primary">
      <span aria-hidden className="h-px w-8 bg-primary" />
      {children}
    </p>
  );
}

/**
 * The hero visual: a real-looking bank SMS turning into a categorized,
 * deduplicated ledger entry — the product's actual mechanic, drawn as UI.
 */
function PipelineCard() {
  return (
    <div className="rounded-lg border bg-card p-5 shadow-sm">
      {/* Incoming SMS */}
      <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground mb-2">
        Incoming · SMS · HDFC Bank
      </p>
      <div className="rounded-md rounded-tl-none border bg-muted/60 px-3.5 py-2.5 font-mono text-[12.5px] leading-relaxed text-muted-foreground">
        Rs.649.00 debited from a/c **3417 on 09-07-26 to VPA netflix.upi@hdfcbank
        (UPI Ref No 519032417846). Not you? Call 18002586161.
      </div>

      {/* Pipeline steps */}
      <div className="my-4 ml-4 flex flex-col gap-1.5 border-l border-dashed pl-5 py-1">
        {["Parsed — amount, account, merchant extracted", "Matched — also in the email statement · kept as one entry", "Categorized — rules first, LLM only if needed"].map((step) => (
          <p key={step} className="relative text-xs text-muted-foreground">
            <span aria-hidden className="absolute -left-[26px] top-1.5 h-2 w-2 rounded-full border border-primary bg-background" />
            {step}
          </p>
        ))}
      </div>

      {/* Resulting ledger row */}
      <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground mb-2">
        In your ledger
      </p>
      <div className="rounded-md border bg-background px-3.5 py-3">
        <div className="flex items-baseline justify-between gap-3">
          <p className="font-semibold text-sm">Netflix</p>
          <p className="font-mono text-sm font-semibold text-foreground">−₹649.00</p>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span className="rounded-full bg-accent px-2 py-0.5 text-accent-foreground font-medium">Subscriptions</span>
          <span>HDFC ••3417</span>
          <span aria-hidden>·</span>
          <span className="inline-flex items-center gap-1">
            <Repeat className="h-3 w-3" /> monthly · next due 9 Aug
          </span>
        </div>
        <p className="mt-2 flex items-center gap-1.5 text-xs text-positive">
          <Check className="h-3.5 w-3.5" /> Verified against 2 sources — no double count
        </p>
      </div>
    </div>
  );
}

export default async function LandingPage() {
  const me = await getServerMe();

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b">
        <div className="mx-auto max-w-6xl px-6 py-4 flex items-center justify-between">
          <span className="font-display text-xl font-bold tracking-tight">
            Fin<span className="text-primary">OS</span>
          </span>
          <nav className="flex items-center gap-2">
            {me ? (
              <Button asChild size="sm"><Link href="/dashboard">Go to Dashboard</Link></Button>
            ) : (
              <>
                <Button asChild variant="ghost" size="sm"><Link href="/login">Log in</Link></Button>
                <Button asChild size="sm"><Link href="/signup">Sign up</Link></Button>
              </>
            )}
          </nav>
        </div>
      </header>

      {/* Hero */}
      <section className="mx-auto max-w-6xl px-6 pt-16 pb-14 sm:pt-24 sm:pb-20 grid lg:grid-cols-[1.1fr_1fr] gap-12 lg:gap-16 items-center">
        <div>
          <Kicker>Self-hosted · Built for India</Kicker>
          <h1 className="mt-5 font-display text-[2.6rem] leading-[1.08] sm:text-6xl font-semibold tracking-tight">
            The ledger that writes itself.
          </h1>
          <p className="mt-6 text-lg leading-relaxed">
            <strong className="font-semibold">
              FinOS is a personal finance tracking application.
            </strong>{" "}
            <span className="text-muted-foreground">
              It automatically imports and categorizes your transactions from bank
              SMS alerts, statement emails and uploaded statements, then tracks
              your bills, subscriptions, investments and net worth — reconciled
              against your actual bank statements, on your own server.
            </span>
          </p>
          <div className="mt-8 flex flex-col sm:flex-row items-start sm:items-center gap-3">
            <DemoLoginButton />
            <Button asChild variant="outline" size="lg" className="w-full sm:w-auto">
              <Link href="#demo">Demo credentials ↓</Link>
            </Button>
          </div>
          <p className="mt-6 text-xs text-muted-foreground uppercase tracking-[0.15em]">
            No manual entry · No ads · No third-party aggregator
          </p>
        </div>
        <PipelineCard />
      </section>

      {/* Facts strip */}
      <section className="border-y bg-card">
        <div className="mx-auto max-w-6xl px-6 grid grid-cols-2 sm:grid-cols-4">
          {[
            ["3", "ingestion channels", "SMS, email, statements"],
            ["12", "asset classes tracked", "banks to gold to EPF"],
            ["5+", "bank formats parsed", "each with its own quirks"],
            ["1", "honest number", "reconciled, not estimated"],
          ].map(([n, label, sub], i) => (
            <div key={label} className={`py-6 px-4 sm:px-6 ${i > 0 ? "border-l" : ""}`}>
              <p className="font-display text-3xl font-semibold text-primary">{n}</p>
              <p className="mt-1 text-sm font-medium">{label}</p>
              <p className="text-xs text-muted-foreground">{sub}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Features — ruled grid, not floating cards */}
      <section className="mx-auto max-w-6xl px-6 py-16">
        <Kicker>What it does</Kicker>
        <h2 className="mt-4 mb-10 font-display text-3xl font-semibold tracking-tight">
          Every rupee, captured and explained.
        </h2>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 border-t border-l">
          {FEATURES.map(({ icon: Icon, title, body }) => (
            <div key={title} className="border-b border-r p-6">
              <Icon className="h-5 w-5 text-primary mb-3" />
              <h3 className="font-semibold mb-1.5">{title}</h3>
              <p className="text-sm text-muted-foreground leading-relaxed">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Coverage — data sources & parsers */}
      <section className="border-y bg-card">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <Kicker>Coverage</Kicker>
          <h2 className="mt-4 font-display text-3xl font-semibold tracking-tight">
            Every source, one ledger.
          </h2>
          <p className="mt-3 text-muted-foreground max-w-2xl leading-relaxed">
            Three ways data gets in — live SMS/email ingestion, uploaded statements, and
            investment connectors — cross-checked against each other so nothing&apos;s
            double-counted and nothing&apos;s missed.
          </p>

          <div className="mt-10 grid lg:grid-cols-3 gap-10">
            {/* Bank statement parsers */}
            <div>
              <h3 className="flex items-center gap-2 font-semibold mb-1">
                <Landmark className="h-4 w-4 text-primary" /> Bank statement parsers
              </h3>
              <p className="text-sm text-muted-foreground mb-4 leading-relaxed">
                A dedicated parser per bank per format — each handles that bank&apos;s own
                password scheme and layout quirks automatically.
              </p>
              <div className="rounded-lg border divide-y">
                {STATEMENT_PARSERS.map(({ bank, coverage, formats }) => (
                  <div key={bank} className="p-3">
                    <div className="flex items-start justify-between gap-3">
                      <p className="text-sm font-medium">{bank}</p>
                      <div className="flex flex-wrap justify-end gap-1">
                        {formats.map((f) => (
                          <span key={f} className="rounded-full border px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
                            {f}
                          </span>
                        ))}
                      </div>
                    </div>
                    <p className="mt-0.5 text-xs text-muted-foreground">{coverage}</p>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-muted-foreground">
                Don&apos;t see your bank? It still ingests via SMS and email — new parsers ship on request.
              </p>
            </div>

            {/* Live ingestion channels */}
            <div>
              <h3 className="font-semibold mb-1">Live ingestion</h3>
              <p className="text-sm text-muted-foreground mb-4 leading-relaxed">
                No uploads needed — these flow in automatically the moment they arrive.
              </p>
              <div className="space-y-4">
                {INGESTION_CHANNELS.map(({ icon: Icon, title, body }) => (
                  <div key={title} className="rounded-lg border p-4">
                    <p className="flex items-center gap-2 text-sm font-medium mb-1.5">
                      <Icon className="h-4 w-4 text-primary" /> {title}
                    </p>
                    <p className="text-xs text-muted-foreground leading-relaxed">{body}</p>
                  </div>
                ))}
              </div>
            </div>

            {/* Investment & holdings connectors */}
            <div>
              <h3 className="font-semibold mb-1">Investments &amp; holdings</h3>
              <p className="text-sm text-muted-foreground mb-4 leading-relaxed">
                Every asset class that isn&apos;t a bank account, kept in the same net-worth number.
              </p>
              <div className="rounded-lg border divide-y">
                {INVESTMENT_CONNECTORS.map(({ icon: Icon, title, body }) => (
                  <div key={title} className="p-3">
                    <p className="flex items-center gap-2 text-sm font-medium mb-1">
                      <Icon className="h-4 w-4 text-primary" /> {title}
                    </p>
                    <p className="text-xs text-muted-foreground leading-relaxed">{body}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Differentiators */}
      <section className="border-y bg-card">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <Kicker>Why not just use a budgeting app?</Kicker>
          <h2 className="mt-4 mb-10 font-display text-3xl font-semibold tracking-tight">
            The differences that matter.
          </h2>
          <div className="grid sm:grid-cols-2 gap-x-12 gap-y-10">
            {DIFFERENTIATORS.map(({ title, body }) => (
              <div key={title} className="border-l-2 border-primary pl-5">
                <h3 className="font-display text-lg font-semibold mb-2">{title}</h3>
                <p className="text-sm text-muted-foreground leading-relaxed">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Roadmap — timeline */}
      <section className="mx-auto max-w-6xl px-6 py-16">
        <Kicker>Roadmap</Kicker>
        <h2 className="mt-4 mb-10 font-display text-3xl font-semibold tracking-tight">
          Where it&apos;s headed.
        </h2>
        <div className="relative ml-2 border-l pl-8 space-y-10">
          {ROADMAP.map(({ phase, title, status, body }) => (
            <div key={phase} className="relative">
              <span
                aria-hidden
                className={`absolute -left-[37.5px] top-1 h-2.5 w-2.5 rounded-full ${
                  status === "Shipped" ? "bg-primary" : "border-2 border-primary bg-background"
                }`}
              />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-display text-sm font-semibold text-primary uppercase tracking-widest">{phase}</span>
                <h3 className="font-semibold">{title}</h3>
                <span className={`text-xs font-medium px-2.5 py-0.5 rounded-full ${statusClass[status]}`}>
                  {status}
                </span>
              </div>
              <p className="mt-1.5 text-sm text-muted-foreground max-w-2xl leading-relaxed">{body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Demo — passbook card */}
      <section id="demo" className="border-y bg-card scroll-mt-6">
        <div className="mx-auto max-w-6xl px-6 py-16 grid lg:grid-cols-2 gap-10 items-center">
          <div>
            <Kicker>Try it now</Kicker>
            <h2 className="mt-4 font-display text-3xl font-semibold tracking-tight">
              Open the demo passbook.
            </h2>
            <p className="mt-4 text-muted-foreground leading-relaxed max-w-md">
              A sandboxed account seeded with realistic (entirely fake) transactions,
              bills and investments. Poke at everything — it resets itself every night.
            </p>
          </div>
          <div className="rounded-lg border border-dashed bg-background p-6">
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground mb-4">
              Demo access · resets nightly at 01:30 UTC
            </p>
            <div className="space-y-3">
              <CopyField label="Email" value={DEMO_EMAIL} />
              <CopyField label="Password" value={DEMO_PASSWORD} />
              <DemoLoginButton className="pt-2" />
            </div>
          </div>
        </div>
      </section>

      <footer className="mx-auto max-w-6xl px-6 py-10 flex flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
        <span className="font-display font-semibold text-foreground">
          Fin<span className="text-primary">OS</span>
        </span>
        <nav className="flex items-center gap-5">
          <Link href="/privacy" className="hover:text-foreground">Privacy Policy</Link>
          <Link href="/terms" className="hover:text-foreground">Terms &amp; Conditions</Link>
          <span className="flex items-center gap-2">
            <Github className="h-4 w-4" /> A personal project.
          </span>
        </nav>
      </footer>
    </div>
  );
}
