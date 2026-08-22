import { LegalPage } from "@/components/legal-page";

export const metadata = { title: "Privacy Policy — FinOS" };

export default function PrivacyPolicyPage() {
  return (
    <LegalPage title="Privacy Policy" updated="August 14, 2026">
      <p className="text-muted-foreground">
        FinOS is a self-hosted personal finance system operated by a single individual
        (&quot;we&quot;, &quot;us&quot;) for a small set of people it tracks finances for
        (&quot;you&quot;). It runs on its own private server — not a shared, multi-tenant SaaS
        product — and this policy explains what data it collects, why, and what happens to it.
      </p>

      <section>
        <h2>What we collect</h2>
        <p>To build your ledger, net worth, and bill tracking, FinOS collects:</p>
        <ul>
          <li>
            <strong>Bank SMS.</strong> If you install the FinOS Android app, transactional SMS
            from your monitored bank senders are forwarded to your account for parsing. Personal
            or non-bank SMS are never collected.
          </li>
          <li>
            <strong>Email statements (Gmail).</strong> If you connect Gmail, FinOS reads
            statement/notification emails and their attachments to extract transactions, and
            applies a Gmail label to messages it has processed (so it doesn&apos;t reprocess
            them). It never sends email, never deletes or trashes messages, and never reads or
            uses email unrelated to financial statements.
          </li>
          <li>
            <strong>Manually uploaded statements</strong> — PDF, CSV, or XLSX files from your
            bank or broker that you upload yourself.
          </li>
          <li>
            <strong>Investment &amp; account data</strong> you connect directly — e.g. a
            CAS/portfolio session (MFCentral) or a broker connection (Groww) — to pull holdings
            and valuations.
          </li>
          <li>
            <strong>The financial data FinOS derives</strong> from the above: transactions,
            balances, categories, recurring subscriptions, bills, and investment holdings.
          </li>
        </ul>
      </section>

      <section>
        <h2>How your Gmail data is used</h2>
        <p>
          The Gmail connection requests the <code>gmail.modify</code> scope, which sounds
          broader than what we actually do with it. In practice FinOS only: reads messages and
          attachments to find bank/broker statements, and applies one of two labels —{" "}
          <code>finos/processed</code> or <code>finos/error</code> — so it knows what it has
          already ingested and never reprocesses the same message. It does not send mail on your
          behalf, does not delete or modify the content of any message, and never shares Gmail
          data with any third party or uses it for advertising. You can revoke access at any time
          from{" "}
          <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
            your Google Account&apos;s connected-apps settings
          </a>{" "}
          or from FinOS&apos;s own Connections page.
        </p>
      </section>

      <section>
        <h2>How we use your data</h2>
        <p>
          Solely to compute and show your own dashboard — spend, net worth, bills, and recurring
          subscriptions. We don&apos;t run ads, sell data, or use it for anything beyond the
          product itself.
        </p>
        <p>
          One exception worth naming specifically: when our category rules can&apos;t confidently
          categorize a transaction, FinOS sends the transaction&apos;s description text and your
          name to a third-party LLM API (Google Gemini or Anthropic, whichever is configured) to
          suggest a category. No account numbers, passwords, or Gmail content are included in
          that call — only the transaction line itself.
        </p>
      </section>

      <section>
        <h2>Where your data lives</h2>
        <p>
          Everything is stored in a Postgres database on a private VPS we control — not a
          third-party cloud data platform. OAuth tokens and other credentials are encrypted at
          rest before being written to the database. Every query is scoped to your own account;
          FinOS has no cross-account reporting or aggregation.
        </p>
      </section>

      <section>
        <h2>Analytics</h2>
        <p>
          FinOS uses Google Analytics to see basic usage — which pages get visited and how often
          — across the whole site, including pages you only reach after logging in. Google
          Analytics receives page paths and standard visitor/device metadata (browser, rough
          location from IP, referrer); it never receives your transactions, balances, account
          numbers, or anything else from your ledger. You can opt out of Google Analytics
          tracking across all sites using the{" "}
          <a
            href="https://tools.google.com/dlpage/gaoptout"
            target="_blank"
            rel="noreferrer"
          >
            Google Analytics Opt-out Browser Add-on
          </a>
          .
        </p>
      </section>

      <section>
        <h2>Sharing</h2>
        <p>
          We do not sell your data, share it with advertisers, or use it to train third-party
          models. The only outbound calls are the LLM categorization fallback and analytics
          described above, and the connections you explicitly set up (Gmail, MFCentral, Groww) to
          pull your own data in.
        </p>
      </section>

      <section>
        <h2>Retention &amp; deletion</h2>
        <p>
          Your data is retained for as long as your account is active. To request deletion of
          your account and all associated data, or to revoke a specific connection, email us at{" "}
          <a href="mailto:hello@example.com">hello@example.com</a>.
        </p>
      </section>

      <section>
        <h2>Children</h2>
        <p>FinOS is not directed at, or knowingly used by, children under 18.</p>
      </section>

      <section>
        <h2>Changes to this policy</h2>
        <p>
          If this policy changes, we&apos;ll update the date at the top of this page. Continued
          use of FinOS after a change means you accept the updated policy.
        </p>
      </section>

      <section>
        <h2>Contact</h2>
        <p>
          Questions about this policy or your data: <a href="mailto:hello@example.com">hello@example.com</a>.
        </p>
      </section>
    </LegalPage>
  );
}
