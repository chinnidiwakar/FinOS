import Link from "next/link";
import { getServerMe } from "@/lib/api/server";
import { Button } from "@/components/ui/button";

export async function LegalPage({
  title,
  updated,
  children,
}: {
  title: string;
  updated: string;
  children: React.ReactNode;
}) {
  const me = await getServerMe();

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b">
        <div className="mx-auto max-w-6xl px-6 py-4 flex items-center justify-between">
          <Link href="/" className="font-display text-xl font-bold tracking-tight">
            Fin<span className="text-primary">OS</span>
          </Link>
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

      <article className="mx-auto max-w-2xl px-6 py-16">
        <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-primary">Legal</p>
        <h1 className="mt-3 font-display text-4xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 text-sm text-muted-foreground">Last updated {updated}</p>

        <div className="mt-10 space-y-9 text-sm leading-relaxed text-foreground [&_h2]:font-display [&_h2]:text-xl [&_h2]:font-semibold [&_h2]:tracking-tight [&_h2]:mb-3 [&_p]:text-muted-foreground [&_p+p]:mt-3 [&_ul]:mt-3 [&_ul]:space-y-1.5 [&_ul]:text-muted-foreground [&_ul]:list-disc [&_ul]:pl-5 [&_a]:text-primary [&_a]:underline [&_a]:underline-offset-2 [&_strong]:text-foreground [&_strong]:font-semibold">
          {children}
        </div>
      </article>

      <footer className="border-t">
        <div className="mx-auto max-w-6xl px-6 py-10 flex flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
          <span className="font-display font-semibold text-foreground">
            Fin<span className="text-primary">OS</span>
          </span>
          <nav className="flex items-center gap-5">
            <Link href="/privacy" className="hover:text-foreground">Privacy Policy</Link>
            <Link href="/terms" className="hover:text-foreground">Terms &amp; Conditions</Link>
            <Link href="/" className="hover:text-foreground">Home</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
