// ETFs are merged into the Stocks bucket (see api/routes/v1/investments.py).
import { redirect } from "next/navigation";
export default function Page() { redirect("/investments?tab=stock"); }
