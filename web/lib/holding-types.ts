// Types with no statement/SMS/email ingest source — balance is set via a manual valuation.
// Lives outside holding-form.tsx (a "use client" module) so server components
// (e.g. accounts/page.tsx) can import it as a plain Set, not an opaque client reference.
export const MANUALLY_VALUED_TYPES = new Set(["ppf", "nps", "gold", "fd", "other", "wallet"]);
