"use client";

import { useState } from "react";
import { Users, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

interface PersonRow {
  id: string;
  name: string;
  email: string | null;
  role: string;
  is_active: boolean;
}

interface Props {
  persons: PersonRow[];
  currentUserId: string;
}

export function UsersCard({ persons: initial, currentUserId }: Props) {
  const [persons, setPersons] = useState<PersonRow[]>(initial);
  const [busy,    setBusy]    = useState<string | null>(null);
  const [err,     setErr]     = useState<string | null>(null);

  async function toggleActive(person: PersonRow) {
    setBusy(person.id);
    setErr(null);
    try {
      const res = await fetch(`/api/v1/persons/${person.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !person.is_active }),
      });
      if (res.ok) {
        const updated = await res.json() as PersonRow;
        setPersons(ps => ps.map(p => p.id === updated.id ? updated : p));
      } else {
        setErr("Failed to update user.");
      }
    } catch {
      setErr("Could not reach the server.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Users className="h-4 w-4" />
          Users
          <Badge variant="secondary" className="ml-auto text-xs">Admin</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {err && <p className="text-xs text-destructive mb-3">{err}</p>}
        <div className="divide-y">
          {persons.map(p => (
            <div key={p.id} className="flex items-center justify-between py-2.5 gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="text-sm font-medium truncate">{p.name}</span>
                  {p.role === "admin" && (
                    <ShieldCheck className="h-3.5 w-3.5 text-primary shrink-0" />
                  )}
                  {!p.is_active && (
                    <Badge variant="destructive" className="text-[10px] px-1 py-0">Disabled</Badge>
                  )}
                </div>
                <p className="text-xs text-muted-foreground truncate">{p.email ?? "no email"}</p>
              </div>
              {p.id !== currentUserId && (
                <Button
                  variant={p.is_active ? "outline" : "default"}
                  size="sm"
                  className="shrink-0 h-7 text-xs"
                  disabled={busy === p.id}
                  onClick={() => toggleActive(p)}
                >
                  {busy === p.id ? "…" : p.is_active ? "Disable" : "Enable"}
                </Button>
              )}
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
