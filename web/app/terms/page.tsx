import { LegalPage } from "@/components/legal-page";

export const metadata = { title: "Terms & Conditions — FinOS" };

export default function TermsPage() {
  return (
    <LegalPage title="Terms & Conditions" updated="August 12, 2026">
      <p className="text-muted-foreground">
        These terms govern your use of FinOS, a self-hosted personal finance tracking tool. By
        using it, you agree to them. If you don&apos;t, please don&apos;t use FinOS.
      </p>

      <section>
        <h2>What FinOS is</h2>
        <p>
          FinOS ingests your bank SMS, statement emails, and uploaded statements, and pulls
          investment data from accounts you connect, to build a single view of your spend, bills,
          and net worth. It runs on infrastructure we operate, for a small set of people we track
          finances for.
        </p>
      </section>

      <section>
        <h2>Not financial advice</h2>
        <p>
          FinOS is a record-keeping and visualization tool. Nothing it shows — categorization,
          net-worth trends, recurring-payment detection, or any other output — is financial,
          investment, tax, or legal advice, and FinOS is not a registered investment adviser or
          financial institution. Decisions you make based on what FinOS shows you are yours
          alone.
        </p>
      </section>

      <section>
        <h2>Accuracy isn&apos;t guaranteed</h2>
        <p>
          Transaction parsing, categorization, and balance/holding data are derived automatically
          from SMS, email, statements, and third-party connections, and can contain errors —
          a mis-parsed amount, a missed transaction, a stale valuation. Always verify anything
          that matters (a bill due date, a balance, a tax figure) against your bank, broker, or
          RTA&apos;s own records before relying on it.
        </p>
      </section>

      <section>
        <h2>Your responsibilities</h2>
        <ul>
          <li>Keep your login credentials and any device running the FinOS app secure.</li>
          <li>Only connect accounts (Gmail, MFCentral, Groww, SMS forwarding) that are your own, or that you have the account holder&apos;s permission to connect.</li>
          <li>Don&apos;t use FinOS to attempt to access, scrape, or disrupt data that isn&apos;t yours.</li>
        </ul>
      </section>

      <section>
        <h2>No uptime guarantee</h2>
        <p>
          FinOS runs on a single self-hosted server, not a redundant commercial platform. We
          aim to keep it available and your data intact, but we don&apos;t guarantee uptime,
          and the service is provided &quot;as is&quot; without warranties of any kind.
        </p>
      </section>

      <section>
        <h2>Your data, your control</h2>
        <p>
          You can disconnect any connected account (Gmail, MFCentral, Groww) at any time from the
          Connections page. You can request full account and data deletion by emailing{" "}
          <a href="mailto:hello@example.com">hello@example.com</a> — see the{" "}
          <a href="/privacy">Privacy Policy</a> for details.
        </p>
      </section>

      <section>
        <h2>Limitation of liability</h2>
        <p>
          To the fullest extent permitted by law, we aren&apos;t liable for any loss or damage
          arising from your use of FinOS, including decisions made based on inaccurate or
          delayed data, or from service downtime or data loss.
        </p>
      </section>

      <section>
        <h2>Changes</h2>
        <p>
          We may update these terms as FinOS changes. We&apos;ll update the date at the top of
          this page when we do; continued use after a change means you accept the update.
        </p>
      </section>

      <section>
        <h2>Governing law</h2>
        <p>These terms are governed by the laws of India.</p>
      </section>

      <section>
        <h2>Contact</h2>
        <p>
          Questions about these terms: <a href="mailto:hello@example.com">hello@example.com</a>.
        </p>
      </section>
    </LegalPage>
  );
}
