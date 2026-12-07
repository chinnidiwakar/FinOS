import { getServerApi } from "@/lib/api/server";
import { UploadForm } from "./upload-form";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollHint } from "@/components/ui/scroll-hint";

export const dynamic = "force-dynamic";

const BANK_FORMATS = [
  { bank: "Axis Bank",      type: "Savings",     format: "PDF",  note: "Net Banking download" },
  { bank: "Axis Bank",      type: "Savings",     format: "CSV",  note: "Net Banking → Download as CSV" },
  { bank: "Axis Bank",      type: "Credit Card", format: "XLSX", note: "Net Banking → Monthly Statement" },
  { bank: "HDFC Bank",      type: "Savings",     format: "TXT · Delimited", note: "Net Banking → Download Account Statement → Delimited — saves as .txt/.csv (columns: Debit Amount / Credit Amount)" },
  { bank: "HDFC Bank",      type: "Savings",     format: "TXT · Text",      note: "Net Banking → Download Account Statement → Text — fixed-width print format (\"Statement of accounts\")" },
  { bank: "HDFC Bank",      type: "Credit Card", format: "CSV",  note: "SmartPay / NeuCoins export" },
  { bank: "SBI Card",       type: "Credit Card", format: "PDF · PULSE / Cashback / other", note: "Emailed monthly from Statements@sbicard.com — password-protected. Add your date of birth (Settings) and the card's real last 4 digits (on the Accounts page) and it unlocks automatically. PULSE, Cashback & other SBI Card products share this layout." },
  { bank: "YES BANK",       type: "Credit Card", format: "PDF · Uni / Uni RuPay", note: "Emailed monthly from estatement@yes.bank.in — password is your Date of Birth (DDMMYYYY). Add your DOB in Settings and it unlocks automatically." },
  { bank: "HDFC Bank",      type: "Savings",     format: "PDF",  note: "\"Combined Email Statement\" emailed monthly — password is your Customer ID" },
  { bank: "Axis Bank",      type: "Savings",     format: "PDF",  note: "\"Interactive One Glance Statement\" / relationship statement emailed monthly (password-protected)" },
  { bank: "SBI",            type: "Savings",     format: "PDF",  note: "Net Banking → Account Statement (password-protected)" },
  { bank: "UCO Bank",       type: "Savings",     format: "PDF",  note: "Net Banking → Account Statement" },
  { bank: "Kotak Mahindra Bank", type: "Savings", format: "PDF", note: "Net Banking → Account Statement (password-protected)" },
  { bank: "IDBI Bank",           type: "Savings", format: "PDF", note: "Net Banking / Email Statement (password is your Customer ID)" },
];

const PPF_FORMATS = [
  { bank: "HDFC Bank", type: "PPF", format: "PDF", note: "Net Banking → PPF account → Statement of account" },
];

export default async function UploadPage() {
  let holdings: Awaited<ReturnType<typeof api.holdings.list>> = [];
  const api = await getServerApi();
  try {
    holdings = await api.holdings.list(true);
  } catch {
    // API offline — handled in UploadForm
  }

  return (
    <div className="space-y-6 max-w-2xl">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">Upload Statement</h1>
        <p className="text-muted-foreground text-sm">
          Upload a bank statement to import transactions, or an HDFC PPF statement to
          backfill your PPF balance history. For Protean NPS statements and Paytm / MMTC-PAMP
          Gold &amp; Silver invoices, upload them directly on the{" "}
          <a href="/investments/nps" className="underline text-primary">NPS</a> or{" "}
          <a href="/investments/gold" className="underline text-primary">Gold &amp; Silver</a> pages.
        </p>
      </div>

      {/* Upload form */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Select file</CardTitle>
        </CardHeader>
        <CardContent>
          <UploadForm holdings={holdings} />
        </CardContent>
      </Card>

      {/* Format guide */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Supported formats</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          <ScrollHint />
          <div className="overflow-x-auto"><table className="w-full text-sm min-w-[600px]">
            <thead>
              <tr className="border-b bg-muted/40">
                <th className="px-6 py-3 text-left font-medium text-muted-foreground">Bank / Source</th>
                <th className="px-6 py-3 text-left font-medium text-muted-foreground">Account Type</th>
                <th className="px-6 py-3 text-left font-medium text-muted-foreground">Format</th>
                <th className="px-6 py-3 text-left font-medium text-muted-foreground">How to get it</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-b bg-muted/20">
                <td colSpan={4} className="px-6 py-2 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Bank Statements
                </td>
              </tr>
              {BANK_FORMATS.map((f, i) => (
                <tr key={i} className="border-b last:border-0">
                  <td className="px-6 py-3 font-medium">{f.bank}</td>
                  <td className="px-6 py-3 text-muted-foreground">{f.type}</td>
                  <td className="px-6 py-3">
                    <Badge variant="outline" className="font-mono text-xs">{f.format}</Badge>
                  </td>
                  <td className="px-6 py-3 text-muted-foreground">{f.note}</td>
                </tr>
              ))}
              <tr className="border-b bg-muted/20">
                <td colSpan={4} className="px-6 py-2 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  PPF Balance History
                </td>
              </tr>
              {PPF_FORMATS.map((f, i) => (
                <tr key={i} className="border-b last:border-0">
                  <td className="px-6 py-3 font-medium">{f.bank}</td>
                  <td className="px-6 py-3 text-muted-foreground">{f.type}</td>
                  <td className="px-6 py-3">
                    <Badge variant="outline" className="font-mono text-xs">{f.format}</Badge>
                  </td>
                  <td className="px-6 py-3 text-muted-foreground">{f.note}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </CardContent>
      </Card>
    </div>
  );
}
