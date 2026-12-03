// ETFs are tracked as their own category in /investments?tab=etf.
import { redirect } from "next/navigation";
export default function Page() { redirect("/investments?tab=etf"); }
