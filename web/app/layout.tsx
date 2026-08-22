import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import Script from "next/script";
import "./globals.css";

// Empty on local/dev builds (see infra/docker/web.Dockerfile) — no script
// renders at all rather than pointing at a real GA4 property.
const GA_MEASUREMENT_ID = process.env.NEXT_PUBLIC_GA_MEASUREMENT_ID;

// Self-hosted (no build-time network fetch) variable serif, weights 400–700.
// Used via `font-display` for headings/brand — body stays the system sans.
// (Inter was tried here to match mobile's body font — see docs/design/tokens.md's
// Fonts section — but a side-by-side look showed the system sans reading better
// for FinOS's body text on web, so it was reverted. Deliberate divergence from
// mobile, not an oversight.)
const fraunces = localFont({
  src: "./fonts/fraunces-var.woff2",
  variable: "--font-display",
  weight: "400 700",
  display: "swap",
});

export const metadata: Metadata = {
  title: "FinOS",
  description:
    "FinOS is a personal finance tracking application. It automatically imports transactions from bank SMS alerts, statement emails and uploaded statements, categorizes them, and tracks bills, subscriptions, investments and net worth in one dashboard.",
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "FinOS",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // viewport-fit=cover lets the bottom tab bar extend into the iOS home
  // indicator area (padded via env(safe-area-inset-bottom)).
  viewportFit: "cover",
  themeColor: "#1e8f62",
};

// Deliberately just the HTML shell — no sidebar/auth logic here. That used
// to live in this file gated by a pathname check, but a root layout persists
// across client-side navigation (Next.js doesn't remount shared layouts on
// soft nav), so a plain <Link> from the public "/" landing page into
// "/dashboard" kept rendering the "no chrome" state computed for "/". The
// sidebar + session-expiry check now live in app/(app)/layout.tsx, its own
// route group, so Next.js treats entering/leaving it as a real layout change
// and always re-renders it correctly.
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `(function(){var t=localStorage.getItem('theme');if(t==='dark'||(!t&&window.matchMedia('(prefers-color-scheme: dark)').matches)){document.documentElement.classList.add('dark')}})()` }} />
      </head>
      <body className={`${fraunces.variable} bg-background antialiased`} suppressHydrationWarning>
        {children}
        {GA_MEASUREMENT_ID && (
          <>
            <Script
              src={`https://www.googletagmanager.com/gtag/js?id=${GA_MEASUREMENT_ID}`}
              strategy="afterInteractive"
            />
            <Script id="ga4-init" strategy="afterInteractive">
              {`
                window.dataLayer = window.dataLayer || [];
                function gtag(){dataLayer.push(arguments);}
                gtag('js', new Date());
                gtag('config', '${GA_MEASUREMENT_ID}');
              `}
            </Script>
          </>
        )}
      </body>
    </html>
  );
}
