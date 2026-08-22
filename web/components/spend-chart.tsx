"use client";
import { Bar, BarChart, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { MonthlySpend } from "@/lib/api";

interface Props {
  data: MonthlySpend[];
}

function shortMonth(m: string) {
  // "2026-04" → "Apr"
  const [y, mo] = m.split("-");
  return new Date(+y, +mo - 1).toLocaleString("en-IN", { month: "short" });
}

function fmt(v: number) {
  if (v >= 100000) return `₹${(v / 100000).toFixed(1)}L`;
  if (v >= 1000)   return `₹${(v / 1000).toFixed(0)}K`;
  return `₹${v}`;
}

export function SpendChart({ data }: Props) {
  const chartData = data.map((d) => ({
    month: shortMonth(d.month),
    spend: Math.abs(parseFloat(d.total)),
    income: parseFloat(d.income ?? "0"),
  }));

  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={chartData} margin={{ top: 4, right: 4, left: 4, bottom: 4 }}>
        <XAxis dataKey="month" tick={{ fontSize: 12 }} axisLine={false} tickLine={false} />
        <YAxis tickFormatter={fmt} tick={{ fontSize: 11 }} axisLine={false} tickLine={false} width={52} />
        <Tooltip
          formatter={(v: number, name: string) => [
            `₹${v.toLocaleString("en-IN")}`,
            name === "income" ? "Income" : "Spend",
          ]}
          cursor={{ fill: "hsl(var(--muted))" }}
          contentStyle={{
            backgroundColor: "hsl(var(--popover))",
            border: "1px solid hsl(var(--border))",
            borderRadius: 6,
            fontSize: 12,
          }}
          labelStyle={{ color: "hsl(var(--foreground))" }}
          itemStyle={{ color: "hsl(var(--foreground))" }}
        />
        <Legend
          formatter={(v: string) => (v === "income" ? "Income" : "Spend")}
          iconType="circle"
          wrapperStyle={{ fontSize: 12 }}
        />
        <Bar dataKey="income" fill="hsl(var(--chart-income))" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="spend" fill="hsl(var(--chart-spend))" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </ResponsiveContainer>
  );
}
