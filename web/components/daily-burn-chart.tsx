"use client";

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { DailySpend } from "@/lib/api";

interface Props {
  daily: DailySpend[];
  prevDaily: DailySpend[];
  month: string; // "YYYY-MM"
}

function fmtAmt(v: number) {
  if (v >= 100000) return `₹${(v / 100000).toFixed(1)}L`;
  if (v >= 1000)   return `₹${(v / 1000).toFixed(0)}K`;
  return `₹${v}`;
}

function dayOfMonth(isoDate: string) {
  return new Date(isoDate).getDate();
}

function toCumulative(daily: DailySpend[]) {
  let cumulative = 0;
  return daily.map(d => {
    cumulative += parseFloat(d.total);
    return { day: dayOfMonth(d.day), amount: cumulative };
  });
}

function buildChartData(
  curr: { day: number; amount: number }[],
  prev: { day: number; amount: number }[],
  totalDays: number,
) {
  const prevByDay = new Map(prev.map(p => [p.day, p.amount]));
  const currByDay = new Map(curr.map(c => [c.day, c.amount]));

  const days = Array.from({ length: totalDays }, (_, i) => i + 1);
  return days.map(d => ({
    day: d,
    current: currByDay.get(d),
    prev: prevByDay.get(d),
  }));
}

export function DailyBurnChart({ daily, prevDaily, month }: Props) {
  const [y, m] = month.split("-").map(Number);
  const totalDays = new Date(y, m, 0).getDate();

  const curr = toCumulative(daily);
  const prev = toCumulative(prevDaily);
  const data = buildChartData(curr, prev, totalDays);

  if (daily.length === 0) return null;

  return (
    <ResponsiveContainer width="100%" height={130}>
      <AreaChart data={data} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="burnGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.25} />
            <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="prevGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="hsl(var(--muted-foreground))" stopOpacity={0.12} />
            <stop offset="95%" stopColor="hsl(var(--muted-foreground))" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <XAxis
          dataKey="day"
          tick={{ fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          interval={4}
          tickFormatter={d => String(d)}
        />
        <YAxis
          tickFormatter={fmtAmt}
          tick={{ fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          width={44}
        />
        <Tooltip
          formatter={(v: number, name: string) => [
            fmtAmt(v),
            name === "current" ? "This month" : "Last month",
          ]}
          labelFormatter={d => `Day ${d}`}
          cursor={{ stroke: "hsl(var(--border))", strokeWidth: 1 }}
          contentStyle={{
            backgroundColor: "hsl(var(--popover))",
            border: "1px solid hsl(var(--border))",
            borderRadius: 6,
            fontSize: 12,
          }}
          labelStyle={{ color: "hsl(var(--foreground))" }}
          itemStyle={{ color: "hsl(var(--foreground))" }}
        />
        {/* Prior month as faint reference */}
        <Area
          type="monotone"
          dataKey="prev"
          stroke="hsl(var(--muted-foreground))"
          strokeWidth={1}
          strokeDasharray="3 3"
          fill="url(#prevGrad)"
          dot={false}
          connectNulls
        />
        {/* Current month */}
        <Area
          type="monotone"
          dataKey="current"
          stroke="hsl(var(--primary))"
          strokeWidth={1.5}
          fill="url(#burnGrad)"
          dot={false}
          connectNulls
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
