// Redirect to the main investments page with the appropriate tab pre-selected.
import { redirect } from "next/navigation";
export default function Page() { redirect("/investments?tab=mutual_fund"); }
