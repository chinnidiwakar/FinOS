"use client";
import {
  Area, AreaChart, CartesianGrid, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import type { NetWorthPoint } from "@/lib/api";
import { formatINR, formatINRSigned } from "@/lib/utils";

interface Props { data: NetWorthPoint[] }

function shortDate(d: string) {
  return new Date(d).toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
}
function fmtY(v: number) {
  const sign = v < 0 ? "-" : "";
  const a = Math.abs(v);
  if (a >= 10000000) return `${sign}₹${(a / 10000000).toFixed(1)}Cr`;
  if (a >= 100000)   return `${sign}₹${(a / 100000).toFixed(1)}L`;
  if (a >= 1000)     return `${sign}₹${(a / 1000).toFixed(0)}K`;
  return `${sign}₹${a}`;
}

export function NetWorthChart({ data }: Props) {
  if (!data.length) return (
    <p className="text-sm text-muted-foreground py-8 text-center">
      No historical data yet — balances are recorded each time you upload a statement.
    </p>
  );

  const chartData = data.map(d => ({
    date:         d.date,
    label:        shortDate(d.date),
    net_worth:    d.net_worth_own ?? d.net_worth,
    gross:        d.net_worth,
    assets:       d.total_assets,
    liabilities:  d.total_liabilities,
  }));

  const latest   = data[data.length - 1];
  const earliest = data[0];
  const latestOwn   = latest.net_worth_own ?? latest.net_worth;
  const earliestOwn = earliest.net_worth_own ?? earliest.net_worth;
  const change   = latestOwn - earliestOwn;
  const isUp     = change >= 0;

  return (
    <div className="space-y-3">
      {/* Summary */}
      <div className="flex items-end gap-4 px-1">
        <div>
          <p className="text-xs text-muted-foreground">Your Net Worth</p>
          <p className="text-2xl font-bold">{formatINRSigned(latestOwn)}</p>
          {latest.net_worth_own != null && latest.net_worth_own !== latest.net_worth && (
            <p className="text-[11px] text-muted-foreground">Gross {formatINRSigned(latest.net_worth)}</p>
          )}
        </div>
        <p className={`text-sm font-medium mb-0.5 ${isUp ? "text-positive" : "text-negative"}`}>
          {isUp ? "▲" : "▼"} {formatINR(Math.abs(change))} since {shortDate(earliest.date)}
        </p>
      </div>

      {/* Chart */}
      <ResponsiveContainer width="100%" height={200}>
        <AreaChart data={chartData} margin={{ top: 4, right: 8, left: 4, bottom: 4 }}>
          <defs>
            <linearGradient id="nwGradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%"  stopColor="hsl(var(--primary))" stopOpacity={0.2} />
              <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
          <XAxis dataKey="label" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
          <YAxis tickFormatter={fmtY} tick={{ fontSize: 10 }} axisLine={false} tickLine={false} width={56} />
          <Tooltip
            formatter={(v: number, name: string): [string, string] => [
              formatINRSigned(v),
              name === "net_worth" ? "Net Worth" : name === "assets" ? "Assets" : "Liabilities",
            ]}
            labelFormatter={(_l, payload) => payload?.[0]?.payload?.date ?? ""}
            contentStyle={{
              backgroundColor: "hsl(var(--popover))",
              border: "1px solid hsl(var(--border))",
              borderRadius: 6,
              fontSize: 12,
            }}
            labelStyle={{ color: "hsl(var(--foreground))" }}
            itemStyle={{ color: "hsl(var(--foreground))" }}
          />
          <Area type="monotone" dataKey="net_worth" stroke="hsl(var(--primary))" strokeWidth={2} fill="url(#nwGradient)" dot={data.length < 15} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
