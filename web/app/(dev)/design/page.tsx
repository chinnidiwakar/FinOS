"use client";

import { useState } from "react";
import { Plug, Info, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogTrigger } from "@/components/ui/dialog";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { Switch } from "@/components/ui/switch";
import { Checkbox } from "@/components/ui/checkbox";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
import { Popover, PopoverTrigger, PopoverContent } from "@/components/ui/popover";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Progress } from "@/components/ui/progress";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuLabel,
} from "@/components/ui/dropdown-menu";
import { Toaster } from "@/components/ui/sonner";
import { StatTile } from "@/components/ui/stat-tile";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterBar } from "@/components/ui/filter-bar";
import { CategoryChip } from "@/components/category-chip";
import { ConnectionStatusBadge, ConnectorCardHeader } from "@/components/connection-status-badge";
import { ThemeToggle } from "@/components/theme-toggle";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="font-display text-xl font-semibold tracking-tight border-b pb-2">{title}</h2>
      <div className="flex flex-wrap items-start gap-4">{children}</div>
    </section>
  );
}

const CATEGORIES = ["Food & Dining", "Groceries", "Rent", "Fuel", "Shopping", "Investments", "Transfer"];

export default function DesignShowcasePage() {
  const [filter, setFilter] = useState<"expenses" | "income">("expenses");
  const [progress, setProgress] = useState(64);

  return (
    <div className="min-h-screen bg-background p-6 md:p-10 space-y-10 max-w-5xl mx-auto">
      <Toaster />
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-3xl font-semibold tracking-tight">FinOS Design System</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Dev-only component showcase — not linked from nav. See docs/design/tokens.md.
          </p>
        </div>
        <ThemeToggle className="w-auto" />
      </div>

      <Section title="Buttons">
        <Button>Default</Button>
        <Button variant="secondary">Secondary</Button>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
        <Button variant="destructive">Destructive</Button>
        <Button variant="link">Link</Button>
        <Button size="sm">Small</Button>
        <Button size="lg">Large</Button>
      </Section>

      <Section title="Badge / Category chip / Connection status">
        <Badge>Default</Badge>
        <Badge variant="secondary">Secondary</Badge>
        <Badge variant="destructive">Destructive</Badge>
        <Badge variant="outline">Outline</Badge>
        {CATEGORIES.slice(0, 4).map((c) => (
          <CategoryChip key={c} category={c} />
        ))}
        <ConnectionStatusBadge status="connected" />
        <ConnectionStatusBadge status="needs-reconnect" />
        <ConnectionStatusBadge status="not-connected" />
      </Section>

      <Section title="Cards / Stat tile">
        <Card className="w-64">
          <CardHeader>
            <CardTitle>Card title</CardTitle>
            <CardDescription>Card description text</CardDescription>
          </CardHeader>
          <CardContent>Card content goes here.</CardContent>
        </Card>
        <StatTile label="Net Worth" value="₹24,79,560" sign="positive" caption="updated just now" className="w-64" />
        <StatTile label="Total Spend" value="₹42,478" sign="negative" className="w-64" />
        <Card className="w-72">
          <CardHeader className="pb-3">
            <CardTitle>
              <ConnectorCardHeader icon={<Plug className="h-4 w-4" />} title="Google" status="connected" />
            </CardTitle>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">Example connector card header.</CardContent>
        </Card>
      </Section>

      <Section title="Filter bar / Tabs">
        <div className="w-full space-y-4">
          <FilterBar
            options={["expenses", "income"] as const}
            selected={filter}
            label={(o) => (o === "expenses" ? "Expenses" : "Income")}
            onSelect={setFilter}
          />
          <Tabs defaultValue="one" className="w-full max-w-sm">
            <TabsList>
              <TabsTrigger value="one">Tab one</TabsTrigger>
              <TabsTrigger value="two">Tab two</TabsTrigger>
              <TabsTrigger value="three">Tab three</TabsTrigger>
            </TabsList>
            <TabsContent value="one">Content for tab one.</TabsContent>
            <TabsContent value="two">Content for tab two.</TabsContent>
            <TabsContent value="three">Content for tab three.</TabsContent>
          </Tabs>
        </div>
      </Section>

      <Section title="Inputs">
        <div className="space-y-1.5 w-56">
          <Label htmlFor="demo-input">Email</Label>
          <Input id="demo-input" placeholder="you@example.com" />
        </div>
        <div className="space-y-1.5 w-56">
          <Label>Category</Label>
          <Select defaultValue="rent">
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CATEGORIES.map((c) => (
                <SelectItem key={c} value={c.toLowerCase()}>
                  {c}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-2 pt-6">
          <Switch id="demo-switch" defaultChecked />
          <Label htmlFor="demo-switch">Auto-sync</Label>
        </div>
        <div className="flex items-center gap-2 pt-6">
          <Checkbox id="demo-checkbox" defaultChecked />
          <Label htmlFor="demo-checkbox">Confirmed</Label>
        </div>
        <RadioGroup defaultValue="date" className="pt-6">
          <div className="flex items-center gap-2">
            <RadioGroupItem value="date" id="r-date" />
            <Label htmlFor="r-date">By date</Label>
          </div>
          <div className="flex items-center gap-2">
            <RadioGroupItem value="amount" id="r-amount" />
            <Label htmlFor="r-amount">By amount</Label>
          </div>
        </RadioGroup>
      </Section>

      <Section title="Overlays: Tooltip / Popover / Dropdown / Dialog">
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="outline">Hover me</Button>
            </TooltipTrigger>
            <TooltipContent>Tooltip content</TooltipContent>
          </Tooltip>
        </TooltipProvider>

        <Popover>
          <PopoverTrigger asChild>
            <Button variant="outline">Open popover</Button>
          </PopoverTrigger>
          <PopoverContent>
            <p className="text-sm">Popover content — used for e.g. bank-select dropdowns.</p>
          </PopoverContent>
        </Popover>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline">Open menu</Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuLabel>Actions</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem>Sync now</DropdownMenuItem>
            <DropdownMenuItem>Edit</DropdownMenuItem>
            <DropdownMenuItem className="text-destructive">
              <Trash2 className="h-3.5 w-3.5 mr-2" /> Disconnect
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>

        <Dialog>
          <DialogTrigger asChild>
            <Button variant="outline">Open dialog</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Dialog title</DialogTitle>
              <DialogDescription>Dialog description text goes here.</DialogDescription>
            </DialogHeader>
          </DialogContent>
        </Dialog>

        <Button variant="outline" onClick={() => toast("Synced 12 holdings as of today.")}>
          <Info className="h-3.5 w-3.5 mr-1.5" /> Trigger toast
        </Button>
      </Section>

      <Section title="Avatar / Progress / Skeleton">
        <Avatar>
          <AvatarFallback>FO</AvatarFallback>
        </Avatar>
        <div className="w-64 space-y-2">
          <Progress value={progress} />
          <Button size="sm" variant="outline" onClick={() => setProgress((p) => (p >= 100 ? 0 : p + 12))}>
            Advance progress
          </Button>
        </div>
        <div className="space-y-2 w-56">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-4 w-1/2" />
        </div>
      </Section>

      <Section title="Table">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Merchant</TableHead>
              <TableHead>Category</TableHead>
              <TableHead className="text-right">Amount</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableRow>
              <TableCell>Netflix</TableCell>
              <TableCell><CategoryChip category="Entertainment" /></TableCell>
              <TableCell className="text-right font-mono">₹649</TableCell>
            </TableRow>
            <TableRow>
              <TableCell>DMart</TableCell>
              <TableCell><CategoryChip category="Groceries" /></TableCell>
              <TableCell className="text-right font-mono">₹2,750</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </Section>

      <Section title="Empty state">
        <EmptyState message="No transactions match this filter." actionLabel="Clear filters" onAction={() => {}} className="w-full border rounded-lg" />
      </Section>

      <Separator />
      <p className="text-xs text-muted-foreground pb-10">
        docs/design/tokens.md · docs/plans/design-system.md
      </p>
    </div>
  );
}
