"use client";

import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { User } from "lucide-react";

interface Props {
  name: string;
  email: string | null;
}

export function AccountCard({ name, email }: Props) {
  const [currentPw, setCurrentPw] = useState("");
  const [newPw,     setNewPw]     = useState("");
  const [showCur,   setShowCur]   = useState(false);
  const [showNew,   setShowNew]   = useState(false);
  const [loading,   setLoading]   = useState(false);
  const [msg,       setMsg]       = useState<{ ok: boolean; text: string } | null>(null);

  async function handleChangePw(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    setLoading(true);
    try {
      const res = await fetch("/api/v1/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current_password: currentPw, new_password: newPw }),
      });
      if (res.ok) {
        setMsg({ ok: true, text: "Password changed successfully." });
        setCurrentPw("");
        setNewPw("");
      } else {
        const data = await res.json();
        const detail = data.detail ?? "";
        if (detail === "Current password is incorrect") {
          setMsg({ ok: false, text: "Current password is incorrect." });
        } else if (typeof detail === "string" && detail.startsWith("Password")) {
          setMsg({ ok: false, text: detail });
        } else {
          setMsg({ ok: false, text: "Failed to change password." });
        }
      }
    } catch {
      setMsg({ ok: false, text: "Could not reach the server." });
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <User className="h-4 w-4" />
          Account
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div>
            <p className="text-muted-foreground text-xs mb-0.5">Name</p>
            <p className="font-medium">{name}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-xs mb-0.5">Email</p>
            <p className="font-medium">{email ?? "—"}</p>
          </div>
        </div>

        <div className="border-t pt-4">
          <p className="text-sm font-medium mb-3">Change Password</p>
          <form onSubmit={handleChangePw} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="cur-pw" className="text-xs">Current Password</Label>
              <div className="relative">
                <Input
                  id="cur-pw"
                  type={showCur ? "text" : "password"}
                  value={currentPw}
                  onChange={e => setCurrentPw(e.target.value)}
                  required
                  autoComplete="current-password"
                  className="pr-10 h-8 text-sm"
                />
                <button type="button" onClick={() => setShowCur(v => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground" tabIndex={-1}>
                  {showCur ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-pw" className="text-xs">New Password <span className="text-muted-foreground">(min 12 chars)</span></Label>
              <div className="relative">
                <Input
                  id="new-pw"
                  type={showNew ? "text" : "password"}
                  value={newPw}
                  onChange={e => setNewPw(e.target.value)}
                  required
                  autoComplete="new-password"
                  className="pr-10 h-8 text-sm"
                />
                <button type="button" onClick={() => setShowNew(v => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground" tabIndex={-1}>
                  {showNew ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>
            {msg && (
              <p className={`text-xs ${msg.ok ? "text-green-600" : "text-destructive"}`}>{msg.text}</p>
            )}
            <Button type="submit" size="sm" disabled={loading}>
              {loading ? "Updating…" : "Update Password"}
            </Button>
          </form>
        </div>
      </CardContent>
    </Card>
  );
}
