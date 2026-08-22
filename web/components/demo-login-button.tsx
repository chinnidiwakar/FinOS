"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { DEMO_EMAIL, DEMO_PASSWORD } from "@/lib/demo";

export function DemoLoginButton({ className }: { className?: string }) {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  async function handleClick() {
    setError(false);
    setLoading(true);
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: DEMO_EMAIL, password: DEMO_PASSWORD }),
      });
      if (res.ok) {
        router.push("/dashboard");
        router.refresh();
      } else {
        setError(true);
      }
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className={className}>
      <Button size="lg" onClick={handleClick} disabled={loading} className="w-full sm:w-auto">
        {loading ? "Logging in…" : "Log in as demo →"}
      </Button>
      {error && (
        <p className="text-sm text-destructive mt-2">
          Couldn&apos;t log in — try the credentials below on the login page instead.
        </p>
      )}
    </div>
  );
}
