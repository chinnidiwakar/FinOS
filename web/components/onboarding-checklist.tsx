import Link from "next/link";
import { Mail, Smartphone, FileUp, ArrowRight, CheckCircle2, Sparkles } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface Step {
  href: string;
  icon: React.ReactNode;
  title: string;
  blurb: string;
  cta: string;
  done?: boolean;
}

export function OnboardingChecklist({ gmailConnected }: { gmailConnected: boolean }) {
  const steps: Step[] = [
    {
      href: "/connections",
      icon: <Mail className="h-5 w-5" />,
      title: "Connect Gmail",
      blurb: "Auto-import bank alerts and statement emails — the fastest way to a fully synced ledger.",
      cta: "Connect",
      done: gmailConnected,
    },
    {
      href: "/settings",
      icon: <Smartphone className="h-5 w-5" />,
      title: "Set up SMS forwarding",
      blurb: "Install the Android app and point your bank's SMS alerts at FinOS for instant transaction capture.",
      cta: "Get token",
    },
    {
      href: "/upload",
      icon: <FileUp className="h-5 w-5" />,
      title: "Upload a statement",
      blurb: "Already have a bank or credit card statement PDF/CSV? Upload it to backfill history in seconds.",
      cta: "Upload",
    },
  ];

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base flex items-center gap-2">
          <Sparkles className="h-4 w-4" /> Welcome to FinOS — let&apos;s get your data in
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          Pick any one to start. Your dashboard fills in automatically once data starts flowing.
        </p>
      </CardHeader>
      <CardContent>
        <div className="grid gap-4 sm:grid-cols-3">
          {steps.map((s) => (
            <Link
              key={s.href}
              href={s.href}
              className="group flex flex-col gap-2 rounded-lg border p-4 hover:border-primary/50 hover:bg-muted/30 transition-colors"
            >
              <div className="flex items-center justify-between">
                <span className="flex h-9 w-9 items-center justify-center rounded-full bg-muted text-foreground">
                  {s.icon}
                </span>
                {s.done && (
                  <span className="flex items-center gap-1 text-xs text-green-600">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Connected
                  </span>
                )}
              </div>
              <p className="text-sm font-medium">{s.title}</p>
              <p className="text-xs text-muted-foreground flex-1">{s.blurb}</p>
              <span className="text-xs font-medium text-primary flex items-center gap-1 mt-1">
                {s.done ? "Manage" : s.cta} <ArrowRight className="h-3 w-3 group-hover:translate-x-0.5 transition-transform" />
              </span>
            </Link>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
