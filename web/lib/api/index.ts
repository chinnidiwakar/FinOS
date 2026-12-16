/**
 * Build a typed API client.
 * Browser: uses the finos_session cookie automatically (same-origin).
 * Server:  pass sessionCookie to forward it to FastAPI via Cookie header.
 */
export function buildApi(options?: { sessionCookie?: string }) {
  const opts = options ?? {};

  const baseUrl = typeof window === "undefined"
    ? `${process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000"}/v1`
    : "/api/v1";

  async function f<T>(path: string, init?: RequestInit): Promise<T> {
    const extraHeaders: Record<string, string> = {};

    if (typeof window === "undefined" && opts.sessionCookie) {
      extraHeaders["Cookie"] = `finos_session=${opts.sessionCookie}`;
    }

    const res = await fetch(`${baseUrl}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...extraHeaders,
        ...init?.headers,
      },
      ...init,
    });

    if (!res.ok) {
      if (res.status === 401 && typeof window !== "undefined") {
        const from = encodeURIComponent(window.location.pathname);
        window.location.href = `/api/auth/force-logout?from=${from}`;
        return new Promise<never>(() => {});
      }
      const body = await res.text();
      throw new Error(`${res.status}: ${body}`);
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return res.json() as Promise<T>;
  }

  return {
    auth: {
      signup: (body: { name: string; email: string; password: string; invite_code: string }) =>
        f<PersonRead>("/auth/signup", { method: "POST", body: JSON.stringify(body) }),
      login: (body: { email: string; password: string }) =>
        f<PersonRead>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
      logout: () =>
        f<{ ok: boolean }>("/auth/logout", { method: "POST" }),
      changePassword: (body: { current_password: string; new_password: string }) =>
        f<{ ok: boolean }>("/auth/change-password", { method: "POST", body: JSON.stringify(body) }),
      me: () =>
        f<PersonRead | null>("/auth/me"),
    },
    holdings: {
      list: (accountsOnly = false) =>
        f<Holding[]>(`/holdings${accountsOnly ? "?accounts_only=true" : ""}`),
      create: (body: Omit<Holding, "id" | "is_active" | "current_balance" | "balance_as_of" | "reconciled">) =>
        f<Holding>("/holdings", { method: "POST", body: JSON.stringify(body) }),
      update: (id: string, body: { nickname?: string; institution?: string | null; is_active?: boolean; metadata?: Record<string, unknown> }) =>
        f<Holding>(`/holdings/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
      delete: (id: string) =>
        f<void>(`/holdings/${id}`, { method: "DELETE" }),
      addValuation: (id: string, body: { value: number; as_of_date?: string }) =>
        f<Holding>(`/holdings/${id}/valuations`, { method: "POST", body: JSON.stringify(body) }),
      autoValuation: (id: string) =>
        f<Holding>(`/holdings/${id}/valuations/auto`, { method: "POST" }),
      metalsRates: () =>
        f<{ gold_24k: number; gold_22k: number; gold_18k: number; silver_999: number | null; currency: string; unit: string }>("/holdings/metals/rates"),
      goldAddPurchase: (id: string, body: { grams: number; total_cost_inr: number; purchase_date?: string }) =>
        f<Holding>(`/holdings/${id}/gold/add-purchase`, { method: "POST", body: JSON.stringify(body) }),
      npsSchemes: (q = "") =>
        f<{ scheme_code: string; scheme_name: string }[]>(`/holdings/nps/schemes?q=${encodeURIComponent(q)}`),
      npsRefreshAll: () =>
        f<{ updated: number }>("/holdings/nps/refresh-all", { method: "POST" }),
    },
    transactions: {
      list: (params?: {
        txn_id?: string;
        account_id?: string;
        from_date?: string;
        to_date?: string;
        search?: string;
        page?: number;
        page_size?: number;
        needs_review?: boolean;
      }) => {
        const q = new URLSearchParams();
        if (params?.txn_id)       q.set("txn_id", params.txn_id);
        if (params?.account_id)   q.set("account_id", params.account_id);
        if (params?.from_date)    q.set("from_date", params.from_date);
        if (params?.to_date)      q.set("to_date", params.to_date);
        if (params?.search)       q.set("search", params.search);
        if (params?.page)         q.set("page", String(params.page));
        if (params?.page_size)    q.set("page_size", String(params.page_size));
        if (params?.needs_review) q.set("needs_review", "true");
        return f<PaginatedTransactions>(`/transactions?${q}`);
      },
      updateCategory: (id: string, user_category: string) =>
        f<Transaction>(`/transactions/${id}/category`, {
          method: "PATCH",
          body: JSON.stringify({ user_category }),
        }),
      updateNotes: (id: string, notes: string | null) =>
        f<Transaction>(`/transactions/${id}/notes`, {
          method: "PATCH",
          body: JSON.stringify({ notes }),
        }),
      updateNature: (id: string, body: { nature: string | null; counterparty_id?: string | null; counterparty_name?: string | null }) =>
        f<Transaction>(`/transactions/${id}/nature`, {
          method: "PATCH",
          body: JSON.stringify(body),
        }),
      create: (body: {
        account_id: string;
        txn_date: string;
        amount: number;
        direction: "debit" | "credit";
        description: string;
        merchant?: string | null;
        category?: string | null;
        txn_type?: string;
        notes?: string | null;
        counter_account_id?: string | null;
      }) =>
        f<Transaction>("/transactions", {
          method: "POST",
          body: JSON.stringify(body),
        }),
      delete: (id: string) =>
        f<{ deleted: number | boolean }>(`/transactions/${id}`, { method: "DELETE" }),
      update: (
        id: string,
        body: {
          account_id?: string;
          txn_date?: string;
          amount?: number;
          direction?: "debit" | "credit";
          description?: string;
          merchant?: string | null;
          category?: string | null;
          txn_type?: string;
          notes?: string | null;
        },
      ) =>
        f<Transaction>(`/transactions/${id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        }),
    },
    counterparties: {
      list: () => f<Counterparty[]>("/counterparties"),
      create: (body: { name: string; relationship?: string | null }) =>
        f<Counterparty>("/counterparties", { method: "POST", body: JSON.stringify(body) }),
      update: (id: string, body: { name?: string; relationship?: string | null }) =>
        f<Counterparty>(`/counterparties/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
      remove: (id: string) =>
        f<void>(`/counterparties/${id}`, { method: "DELETE" }),
    },
    dashboard: {
      summary: () => f<DashboardSummary>("/dashboard/summary"),
    },
    spend: {
      summary: (month: string) =>
        f<SpendSummary>(`/spend/summary?month=${month}`),
      transactions: (params: {
        month: string;
        category?: string;
        review?: boolean;
        sort?: "date" | "amount";
        txn_type_filter?: string;
        page?: number;
        page_size?: number;
      }) => {
        const q = new URLSearchParams({ month: params.month });
        if (params.category)         q.set("category", params.category);
        if (params.review)           q.set("review", "true");
        if (params.sort)             q.set("sort", params.sort);
        if (params.txn_type_filter)  q.set("txn_type_filter", params.txn_type_filter);
        if (params.page)             q.set("page", String(params.page));
        if (params.page_size)        q.set("page_size", String(params.page_size));
        return f<PaginatedTransactions>(`/spend/transactions?${q}`);
      },
      confirmAll: (month: string) =>
        f<{ confirmed: number }>(`/spend/confirm-all?month=${month}`, { method: "POST" }),
      breakdown: (params: {
        month: string;
        group_by: "merchant" | "subcategory";
        category?: string;
        limit?: number;
      }) => {
        const q = new URLSearchParams({ month: params.month, group_by: params.group_by });
        if (params.category) q.set("category", params.category);
        if (params.limit)    q.set("limit", String(params.limit));
        return f<BreakdownRow[]>(`/spend/breakdown?${q}`);
      },
      recurring: () => f<RecurringTransaction[]>("/spend/recurring"),
      cashflow: (month: string) => f<CashflowSummary>(`/spend/cashflow?month=${month}`),
    },
    statements: {
      upload: (file: File, holdingId: string, password?: string) => {
        const form = new FormData();
        form.append("file", file);
        form.append("holding_id", holdingId);
        if (password) form.append("password", password);
        return fetch(`${baseUrl}/statements/upload?holding_id=${holdingId}`, {
          method: "POST",
          body: form,
        }).then(async (res) => {
          if (!res.ok) throw new Error(await res.text());
          return res.json() as Promise<UploadResult>;
        });
      },
    },
    categories: {
      standardList: () => f<string[]>("/categories/standard"),
      usedList:     () => f<string[]>("/categories/used"),
      listRules:    ()  => f<CategoryRule[]>("/categories/rules"),
      createRule: (body: CategoryRuleWritable) =>
        f<CategoryRule>("/categories/rules", { method: "POST", body: JSON.stringify(body) }),
      updateRule: (id: string, body: Partial<CategoryRuleWritable> | { is_active: boolean }) =>
        f<CategoryRule>(`/categories/rules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
      deleteRule: (id: string) =>
        f<void>(`/categories/rules/${id}`, { method: "DELETE" }),
      apply: (useLlm = true) =>
        f<ApplyResult>(`/categories/apply?use_llm=${useLlm}`, { method: "POST" }),
    },
    investments: {
      portfolio:       () => f<PortfolioSummary>("/investments/portfolio"),
      netWorthHistory: () => f<NetWorthPoint[]>("/investments/net-worth-history"),
      syncGroww: (result: Record<string, unknown>, asOf?: string) =>
        f<SyncResult>("/sync/groww", { method: "POST", body: JSON.stringify({ result, as_of: asOf }) }),
      syncIndMoneyMf: (holdings: Record<string, unknown>[], asOf?: string) =>
        f<SyncResult>("/sync/indmoney-mf", { method: "POST", body: JSON.stringify({ holdings, as_of: asOf }) }),
      syncIndMoneyUs: (holdings: Record<string, unknown>[], asOf?: string) =>
        f<SyncResult>("/sync/indmoney-us", { method: "POST", body: JSON.stringify({ holdings, as_of: asOf }) }),
      syncIndMoneyNps: (holdings: Record<string, unknown>[], asOf?: string) =>
        f<SyncResult>("/sync/indmoney-nps", { method: "POST", body: JSON.stringify({ holdings, as_of: asOf }) }),
      syncIndMoneyPpf: (holdings: Record<string, unknown>[], asOf?: string) =>
        f<SyncResult>("/sync/indmoney-ppf", { method: "POST", body: JSON.stringify({ holdings, as_of: asOf }) }),
      syncPpfStatement: (file: File, password?: string) => {
        const form = new FormData();
        form.append("file", file);
        if (password) form.append("password", password);
        return fetch(`${baseUrl}/sync/ppf-statement`, {
          method: "POST",
          body: form,
        }).then(async (res) => {
          if (!res.ok) { const t = await res.text(); throw new Error(`${res.status}: ${t}`); }
          return res.json() as Promise<PPFStatementSyncResult>;
        });
      },
    },
    ingest: {
      smsStatus: () => f<SMSStatus>("/ingest/sms/status"),
      smsToken: () => f<{ token: string }>("/ingest/sms/token"),
      rotateSmsToken: () => f<{ token: string }>("/ingest/sms/token/rotate", { method: "POST" }),
      activity: (params?: { channel?: string; status?: string; failures_only?: boolean; limit?: number }) => {
        const q = new URLSearchParams();
        if (params?.channel) q.set("channel", params.channel);
        if (params?.status) q.set("status", params.status);
        if (params?.failures_only) q.set("failures_only", "true");
        if (params?.limit) q.set("limit", String(params.limit));
        const qs = q.toString();
        return f<IngestEvent[]>(`/ingest/activity${qs ? `?${qs}` : ""}`);
      },
      unsupported: () => f<UnsupportedSender[]>("/ingest/activity/unsupported"),
      unknownAccounts: () => f<UnknownAccount[]>("/ingest/unknown-accounts"),
      dismissUnknownAccount: (bank: string, last4: string) =>
        f<void>("/ingest/unknown-accounts/dismiss", {
          method: "POST",
          body: JSON.stringify({ bank, last4 }),
        }),
      reconcile: (opts?: { last4?: string; limit?: number; offset?: number; days?: number; include_sms?: boolean }) =>
        f<ReconcileResult>("/ingest/reconcile", {
          method: "POST",
          body: JSON.stringify({
            last4: opts?.last4 ?? null,
            limit: opts?.limit ?? 25,
            offset: opts?.offset ?? 0,
            days: opts?.days ?? null,
            include_sms: opts?.include_sms ?? true,
          }),
        }),
      retryEvent: (eventId: string) =>
        f<{ status: string }>(`/ingest/events/${eventId}/retry`, { method: "POST" }),
      smsSenders: {
        list: () => f<SmsSenderRule[]>("/ingest/sms/senders/manage"),
        create: (body: { sender_pattern: string; provider: string; kind: "bank" | "wallet" }) =>
          f<SmsSenderRule>("/ingest/sms/senders/manage", { method: "POST", body: JSON.stringify(body) }),
        setActive: (id: string, is_active: boolean) =>
          f<SmsSenderRule>(`/ingest/sms/senders/manage/${id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active }),
          }),
        delete: (id: string) =>
          f<{ deleted: boolean }>(`/ingest/sms/senders/manage/${id}`, { method: "DELETE" }),
      },
    },
    persons: {
      list: () => f<PersonRead[]>("/persons"),
      setActive: (id: string, is_active: boolean) =>
        f<PersonRead>(`/persons/${id}`, { method: "PATCH", body: JSON.stringify({ is_active }) }),
      resetData: (id: string) =>
        f<{ person_name: string; deleted: Record<string, number> }>(
          `/persons/${id}/data?confirm=true`, { method: "DELETE" }
        ),
    },
    statementSecrets: {
      status: () =>
        f<{ dob_set: boolean; overrides_count: number }>("/statement-secrets/"),
      setDob: (dob: string) =>
        fetch(`${baseUrl}/statement-secrets/dob`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ dob }),
        }).then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
      clearDob: () =>
        fetch(`${baseUrl}/statement-secrets/dob`, { method: "DELETE" })
          .then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
      holdingStatus: (holdingId: string) =>
        f<{ name_on_card_set: boolean; password_set: boolean }>(`/statement-secrets/holdings/${holdingId}`),
      setHoldingOverride: (holdingId: string, body: { name_on_card?: string | null; password?: string | null }) =>
        fetch(`${baseUrl}/statement-secrets/holdings/${holdingId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }).then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
      clearHoldingOverride: (holdingId: string) =>
        fetch(`${baseUrl}/statement-secrets/holdings/${holdingId}`, { method: "DELETE" })
          .then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
    },
    bills: {
      list: (kind?: string) =>
        f<Bill[]>(`/bills${kind ? `?kind=${kind}` : ""}`),
      summary: () => f<BillsSummary>("/bills/summary"),
      digest: () => f<BillDigest>("/bills/digest"),
      create: (body: {
        kind?: string;
        category?: BillCategory | null;
        biller: string;
        amount_due: string | number;
        min_due?: string | number | null;
        due_date: string;
        account_id?: string | null;
        statement_period?: string | null;
      }) => f<Bill>("/bills", { method: "POST", body: JSON.stringify(body) }),
      patch: (id: string, status: "paid" | "dismissed" | "open") =>
        f<Bill>(`/bills/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    },
    insurance: {
      dashboard: () => f<InsuranceDashboard>("/insurance/dashboard"),
      listPolicies: (params?: { policy_category?: string; policy_type?: string; policy_status?: string }) => {
        const sp = new URLSearchParams();
        if (params?.policy_category) sp.set("policy_category", params.policy_category);
        if (params?.policy_type) sp.set("policy_type", params.policy_type);
        if (params?.policy_status) sp.set("policy_status", params.policy_status);
        const qs = sp.toString();
        return f<InsurancePolicy[]>(`/insurance/policies${qs ? `?${qs}` : ""}`);
      },
      getPolicy: (id: string) => f<InsurancePolicyDetail>(`/insurance/policies/${id}`),
      createPolicy: (body: InsurancePolicyCreate) =>
        f<InsurancePolicyDetail>("/insurance/policies", { method: "POST", body: JSON.stringify(body) }),
      updatePolicy: (id: string, body: Partial<InsurancePolicyCreate>) =>
        f<InsurancePolicyDetail>(`/insurance/policies/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
      deletePolicy: (id: string) =>
        fetch(`${baseUrl}/insurance/policies/${id}`, { method: "DELETE" })
          .then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
      addMember: (policyId: string, body: PolicyMemberCreate) =>
        f<PolicyMember>(`/insurance/policies/${policyId}/members`, { method: "POST", body: JSON.stringify(body) }),
      removeMember: (policyId: string, memberId: string) =>
        fetch(`${baseUrl}/insurance/policies/${policyId}/members/${memberId}`, { method: "DELETE" })
          .then(res => { if (!res.ok && res.status !== 204) throw new Error(`${res.status}`); }),
      listPremiums: (policyId: string) =>
        f<PolicyPremium[]>(`/insurance/policies/${policyId}/premiums`),
      addPremium: (policyId: string, body: PolicyPremiumCreate) =>
        f<PolicyPremium>(`/insurance/policies/${policyId}/premiums`, { method: "POST", body: JSON.stringify(body) }),
      generatePremiums: (policyId: string, lookaheadDays = 60) =>
        f<PolicyPremium[]>(`/insurance/policies/${policyId}/premiums/generate?lookahead_days=${lookaheadDays}`, {
          method: "POST",
        }),
      updatePremium: (premiumId: string, body: Partial<PolicyPremiumCreate>) =>
        f<PolicyPremium>(`/insurance/premiums/${premiumId}`, { method: "PATCH", body: JSON.stringify(body) }),
      reconcilePremiums: (policyId?: string) =>
        f<PremiumReconcileResult>(`/insurance/premiums/reconcile${policyId ? `?policy_id=${policyId}` : ""}`, {
          method: "POST",
        }),
      listDocuments: (policyId: string) =>
        f<PolicyDocument[]>(`/insurance/policies/${policyId}/documents`),
      uploadDocument: async (policyId: string, file: File, documentType = "other") => {
        const form = new FormData();
        form.append("file", file);
        form.append("document_type", documentType);
        const res = await fetch(`${baseUrl}/insurance/policies/${policyId}/documents`, {
          method: "POST",
          body: form,
        });
        if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
        return res.json() as Promise<PolicyDocument>;
      },
      documentDownloadUrl: (docId: string) => `${baseUrl}/insurance/documents/${docId}/download`,
      attestDocument: (policyId: string, docId: string, body?: { field_names?: string[]; notes?: string }) =>
        f<PolicyVerificationEvent[]>(`/insurance/policies/${policyId}/documents/${docId}/attest`, {
          method: "POST",
          body: JSON.stringify(body ?? {}),
        }),
      verificationSummary: () => f<VerificationSummary>("/insurance/verification/summary"),
      confirmVerification: (eventId: string, acceptedValue?: string) =>
        f<PolicyVerificationEvent>(`/insurance/verification/${eventId}/confirm`, {
          method: "POST",
          body: JSON.stringify({ accepted_value: acceptedValue ?? null }),
        }),
      rejectVerification: (eventId: string, notes?: string) =>
        f<PolicyVerificationEvent>(`/insurance/verification/${eventId}/reject`, {
          method: "POST",
          body: JSON.stringify({ notes: notes ?? null }),
        }),
    },
    recurring: {
      list: () => f<RecurringList>("/recurring"),
      sync: (useLlm = true) =>
        f<RecurringSyncResult>(`/recurring/sync?use_llm=${useLlm}`, { method: "POST" }),
      patch: (id: string, status: RecurringStatus) =>
        f<RecurringSeries>(`/recurring/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    },
    connections: {
      list: () => f<ConnectionsResponse>("/connections"),
      authorize: (provider: string) =>
        f<{ auth_url: string }>(`/connections/${provider}/authorize`),
      setAutoSync: (id: string, auto_sync: boolean) =>
        f<Connection>(`/connections/${id}`, { method: "PATCH", body: JSON.stringify({ auto_sync }) }),
      disconnect: (id: string) =>
        f<{ ok: boolean }>(`/connections/${id}`, { method: "DELETE" }),
      syncNow: (id: string) =>
        f<{ ok: boolean; counts: Record<string, number> }>(`/connections/${id}/sync`, { method: "POST" }),
      emailLog: (limit = 50) =>
        f<EmailMessage[]>(`/connections/messages?limit=${limit}`),
    },
    connectors: {
      growwStatus: () => f<GrowwStatus>("/connectors/groww"),
      growwSave: (body: { totp_token: string; totp_secret: string }) =>
        f<GrowwStatus>("/connectors/groww", { method: "PUT", body: JSON.stringify(body) }),
      growwSync: () => f<SyncResult>("/connectors/groww/sync", { method: "POST" }),
      growwDisconnect: () => f<{ ok: boolean }>("/connectors/groww", { method: "DELETE" }),
      mfcentralStatus: () => f<MFCentralStatus>("/connectors/mfcentral"),
      mfcentralSave: (body: { pan: string; security_answer: string }) =>
        f<MFCentralStatus>("/connectors/mfcentral", { method: "PUT", body: JSON.stringify(body) }),
      mfcentralSync: () => f<SyncResult>("/connectors/mfcentral/sync", { method: "POST" }),
      mfcentralDisconnect: () => f<{ ok: boolean }>("/connectors/mfcentral", { method: "DELETE" }),
      zerodhaStatus: () => f<ZerodhaStatus>("/connectors/zerodha"),
      zerodhaSave: (body: { api_key: string; api_secret: string }) =>
        f<ZerodhaStatus>("/connectors/zerodha", { method: "PUT", body: JSON.stringify(body) }),
      zerodhaLoginUrl: () => f<{ url: string }>("/connectors/zerodha/login-url"),
      zerodhaSync: () => f<ZerodhaSyncResult>("/connectors/zerodha/sync", { method: "POST" }),
      zerodhaDisconnect: () => f<{ ok: boolean }>("/connectors/zerodha", { method: "DELETE" }),
    },
    reconciliation: {
      summary: (from: string, to: string) =>
        f<ReconciliationSummary>(`/reconciliation/summary?from=${from}&to=${to}`),
    },
    mcp: {
      token: () => f<{ token: string }>("/mcp/token"),
      rotateToken: () => f<{ token: string }>("/mcp/token/rotate", { method: "POST" }),
      pendingAuthorization: (requestId: string) =>
        f<{ client_name: string; scopes: string[] }>(`/mcp/oauth/pending/${requestId}`),
      approveAuthorization: (requestId: string) =>
        f<{ redirect_uri: string }>(`/mcp/oauth/pending/${requestId}/approve`, { method: "POST" }),
      denyAuthorization: (requestId: string) =>
        f<{ redirect_uri: string }>(`/mcp/oauth/pending/${requestId}/deny`, { method: "POST" }),
      grants: () => f<McpOAuthGrant[]>("/mcp/oauth/grants"),
      revokeGrant: (id: string) =>
        f<{ ok: boolean }>(`/mcp/oauth/grants/${id}/revoke`, { method: "POST" }),
    },
  };
}

/** Default client — uses finos_session cookie automatically via same-origin (browser). */
export const api = buildApi();

// ── Types ──────────────────────────────────────────────────────────────────────

export interface PersonRead {
  id:        string;
  name:      string;
  email?:    string | null;
  role?:     string;
  is_active?: boolean;
}

export interface Connection {
  id: string;
  provider: string;
  external_account: string | null;
  status: string;
  auto_sync: boolean;
  last_synced_at: string | null;
  last_error: string | null;
}

export interface ProviderCard {
  key: string;
  display_name: string;
  description: string;
  configured: boolean;
  connections: Connection[];
}

export interface ConnectionsResponse {
  providers: ProviderCard[];
}

export interface McpOAuthGrant {
  id: string;
  client_name: string;
  scopes: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface IngestEvent {
  id: string;
  channel: string;
  person_id: string | null;
  status: string;
  sender: string | null;
  subject: string | null;
  raw_body: string | null;
  bank: string | null;
  last4: string | null;
  amount: string | null;
  direction: string | null;
  txn_ref: string | null;
  error: string | null;
  txn_id: string | null;
  external_id: string | null;
  received_at: string | null;
  processed_at: string;
}

export interface UnknownAccount {
  bank: string;
  last4: string;
  account_kind: string;       // "savings_account" | "credit_card"
  institution: string;
  suggested_nickname: string;
  count: number;
  sample_amount: string | null;
  sample_direction: string | null;
  last_seen: string;
  sample_raw_body: string | null;
  sample_sender: string | null;
  sample_subject: string | null;
}

export interface ReconcileResult {
  recovered: number;
  still_skipped: number;
  errors: number;
  remaining: number;
  sms_recovered: number;
  sms_still_skipped?: number;
  sms_errors?: number;
}

export interface HealthPolicyDetails {
  policy_id?: string;
  total_sum_insured: string | null;
  individual_sum_insured: string | null;
  floater_sum_insured: string | null;
  room_rent_limit: string | null;
  icu_limit: string | null;
  co_payment_percentage: string | null;
  deductible_amount: string | null;
  restoration_benefit: string | null;
  no_claim_bonus: string | null;
  cumulative_bonus: string | null;
  pre_existing_disease_waiting_period: string | null;
  specific_disease_waiting_period: string | null;
  initial_waiting_period: string | null;
  domiciliary_cover: boolean | null;
  day_care_cover: boolean | null;
  ambulance_cover: string | null;
  maternity_cover: string | null;
  organ_donor_cover: boolean | null;
  consumables_cover: boolean | null;
  network_hospital_information: string | null;
  policy_wording_version: string | null;
}

export interface LifePolicyDetails {
  policy_id?: string;
  plan_name: string | null;
  plan_number: string | null;
  basic_sum_assured: string | null;
  policy_term_years: number | null;
  premium_paying_term_years: number | null;
  commencement_age: number | null;
  maturity_age: number | null;
  guaranteed_benefits: string | null;
  declared_bonus: string | null;
  vested_bonus: string | null;
  terminal_bonus: string | null;
  survival_benefits: string | null;
  maturity_benefit_estimate: string | null;
  surrender_value: string | null;
  loan_eligibility: boolean | null;
  loan_amount: string | null;
  nominee_information: string | null;
}

export interface PolicyMemberCreate {
  person_name: string;
  relationship: "self" | "spouse" | "child" | "parent" | "other";
  date_of_birth?: string | null;
  member_type?: string | null;
  individual_sum_insured?: string | number | null;
  notes?: string | null;
}

export interface PolicyMember extends PolicyMemberCreate {
  id: string;
  policy_id: string;
}

export interface PolicyDataSource {
  id: string;
  policy_id: string;
  field_name: string;
  source_type: string;
  source_reference: string | null;
  source_timestamp: string | null;
  verified_at: string | null;
  valid_until: string | null;
  confidence_score: string | null;
  verification_status: string;
  extracted_value: string | null;
}

export interface PolicyVerificationEvent {
  id: string;
  policy_id: string;
  field_name: string;
  previous_value: string | null;
  proposed_value: string | null;
  accepted_value: string | null;
  source_type: string;
  source_reference: string | null;
  event_type: string;
  detected_at: string;
  confirmed_at: string | null;
  confirmed_by: string | null;
  verification_status: string;
}

export interface InsurancePolicy {
  id: string;
  person_id: string;
  provider: string;
  policy_number_masked: string | null;
  policy_name: string;
  policy_category: "health" | "life" | "other";
  policy_type: string;
  policy_owner: string;
  commencement_date: string | null;
  expiry_date: string | null;
  maturity_date: string | null;
  sum_assured: string | null;
  premium_amount: string | null;
  premium_frequency: string;
  next_premium_date: string | null;
  grace_period_days: number | null;
  policy_status: string;
  currency: string;
  notes: string | null;
  verification_status: string;
  last_verified_at: string | null;
  last_verified_source: string | null;
  member_count: number;
  created_at: string;
  updated_at: string;
}

export interface InsurancePolicyDetail extends InsurancePolicy {
  health_details: HealthPolicyDetails | null;
  life_details: LifePolicyDetails | null;
  members: PolicyMember[];
  data_sources: PolicyDataSource[];
  verification_events: PolicyVerificationEvent[];
  consolidated_provenance?: ConsolidatedFieldProvenance[];
}

export interface ConsolidatedFieldProvenance {
  field_name: string;
  current_value: string | null;
  verification_status: string;
  confidence_score: string;
  source_count: number;
  sources: PolicyDataSource[];
}

export interface InsurancePolicyCreate {
  provider: string;
  policy_number?: string | null;
  policy_name: string;
  policy_category: "health" | "life" | "other";
  policy_type: string;
  policy_owner: string;
  commencement_date?: string | null;
  expiry_date?: string | null;
  maturity_date?: string | null;
  sum_assured?: string | number | null;
  premium_amount?: string | number | null;
  premium_frequency?: string;
  next_premium_date?: string | null;
  grace_period_days?: number | null;
  policy_status?: string;
  notes?: string | null;
  health_details?: Partial<HealthPolicyDetails> | null;
  life_details?: Partial<LifePolicyDetails> | null;
}

export interface InsuranceDashboard {
  total_policies: number;
  active_policies: number;
  total_health_cover: string;
  total_life_cover: string;
  annual_premium_commitment: string;
  single_premium_total: string;
  covered_members_count: number;
  verified_policies: number;
  review_due_policies: number;
  unverified_policies: number;
  conflicting_policies: number;
  upcoming_premiums: InsurancePolicy[];
  upcoming_renewals: InsurancePolicy[];
}

export interface PolicyPremium {
  id: string;
  policy_id: string;
  due_date: string;
  expected_amount: string;
  actual_amount: string | null;
  paid_date: string | null;
  payment_status: string;
  payment_method: string | null;
  transaction_id: string | null;
  bill_id: string | null;
  receipt_document_id: string | null;
  insurer_reference: string | null;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface PolicyPremiumCreate {
  due_date: string;
  expected_amount: string | number;
  actual_amount?: string | number | null;
  paid_date?: string | null;
  payment_status?: string;
  payment_method?: string | null;
  insurer_reference?: string | null;
}

export interface PremiumReconcileSuggestion {
  premium_id: string;
  policy_id: string;
  policy_name: string;
  provider: string;
  due_date: string;
  expected_amount: string;
  transaction_id: string;
  txn_date: string;
  txn_amount: string;
  txn_description: string;
  confidence: number;
  reason: string;
}

export interface PremiumReconcileResult {
  auto_reconciled: PolicyPremium[];
  suggestions: PremiumReconcileSuggestion[];
}

export interface PolicyDocument {
  id: string;
  policy_id: string;
  document_type: string;
  document_name: string;
  content_type: string | null;
  file_size: number | null;
  issue_date: string | null;
  expiry_date: string | null;
  uploaded_at: string;
  source: string;
  verification_status: string;
}

export interface VerificationSummary {
  total_policies: number;
  verified: number;
  recently_updated: number;
  review_due: number;
  unverified: number;
  conflicting_data: number;
  expired_information: number;
  pending_events: PolicyVerificationEvent[];
}

export interface SmsSenderRule {
  id: string;
  sender_pattern: string;
  provider: string;
  kind: "bank" | "wallet";
  is_active: boolean;
}

export interface UnsupportedSender {
  channel: string;
  sender: string;
  count: number;
  last_seen: string;
  sample_subject: string | null;
  sample_raw_body: string | null;
  parser_candidate: boolean;
  classification: "unrouted" | "parser_drift" | "noise";
  txn_signal: string | null;
}

export interface EmailMessage {
  gmail_msg_id: string;
  status: string;
  sender: string | null;
  subject: string | null;
  error: string | null;
  txn_id: string | null;
  received_at: string | null;
  processed_at: string | null;
}

export interface Holding {
  id: string;
  holding_type: string;
  nickname: string;
  institution: string | null;
  current_balance: string | null;
  balance_as_of: string | null;
  currency: string;
  is_asset: boolean;
  is_active: boolean;
  metadata: Record<string, unknown>;
  reconciled?: number | null;
}

export interface Transaction {
  id: string;
  txn_date: string;
  txn_time: string | null;
  amount: string;
  txn_type: string;
  description_raw: string;
  merchant_clean: string | null;
  txn_ref: string | null;
  category: string | null;
  user_category: string | null;
  notes: string | null;
  nature: string | null;
  counterparty_id: string | null;
  account_id: string;
  source: string;
  confidence: string;
  is_pending: boolean;
  observation_count: number;
  needs_review: boolean;
}

export interface PaginatedTransactions {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
}

export type MoneyNature =
  | "lending" | "reimbursement" | "custody" | "borrowing" | "pass_through";

export interface Counterparty {
  id: string;
  name: string;
  relationship: string | null;
  owed_to_you: string;   // they owe me
  held_by_you: string;   // I hold for them
  txn_count: number;
  last_txn_date: string | null;
}

export interface MonthlySpend {
  month: string;
  total: string;   // spend (absolute value)
  income: string;  // credits, same exclusions as /spend
  txn_count: number;
}

export interface DashboardSummary {
  monthly_spend: MonthlySpend[];
  recent_transactions: Transaction[];
  total_transactions: number;
  accounts: Holding[];
  net_worth: string;
  net_worth_gross: string | null;
  net_worth_own: string | null;
  counterparty_receivable: string;
  counterparty_payable: string;
  total_investments: string;
  net_worth_as_of: string | null;
  net_worth_synced_at: string | null;
}

export interface UploadResult {
  filename: string;
  parser: string;
  parser_label: string | null;
  inserted: number;
  skipped: number;
}

export interface NetWorthPoint {
  date: string;
  net_worth: number;
  net_worth_own: number | null;
  total_assets: number;
  total_liabilities: number;
}

export interface AllocationItem {
  type: "expense" | "investment" | "transfer" | "cc_payment";
  label: string;
  total: string;
  pct: number;
  txn_count: number;
  excluded_from_total: boolean;
}

export interface CashflowSummary {
  month: string;
  total_in: string;
  total_out: string;
  items: AllocationItem[];
  note: string | null;
}

export interface DailySpend {
  day: string;
  total: string;
}

export interface BreakdownRow {
  label: string;
  total: string;
  txn_count: number;
}

export interface RecurringTransaction {
  merchant: string;
  kind: string;
  cadence: "mandate" | "monthly" | "quarterly" | "annual" | "irregular";
  confidence: "high" | "medium" | "uncertain";
  typical_amount: number;
  amount_varies: boolean;
  months_seen: number;
  occurrences: number;
  last_seen: string;
  next_expected: string | null;
}

export type RecurringStatus =
  | "active" | "candidate" | "confirmed" | "rejected" | "dismissed";

export interface RecurringSeries {
  id: string;
  merchant_label: string;
  kind: string;
  cadence: "mandate" | "monthly" | "quarterly" | "annual" | "irregular";
  confidence: "high" | "medium" | "uncertain";
  status: RecurringStatus;
  typical_amount: string;
  amount_varies: boolean;
  occurrences: number;
  months_seen: number;
  median_gap_days: number | null;
  first_seen: string | null;
  last_seen: string | null;
  next_expected: string | null;
  suggested_category: string | null;
  llm_verdict: string | null;
  llm_reason: string | null;
  last_detected_at: string | null;
}

export interface RecurringList {
  active: RecurringSeries[];
  candidates: RecurringSeries[];
}

export interface RecurringSyncResult {
  detected: number;
  high: number;
  medium: number;
  uncertain: number;
  adjudicated: number;
}

export interface InvestmentHolding {
  id: string;
  holding_type: string;
  subtype: string | null;
  nickname: string;
  trading_symbol: string | null;
  isin: string | null;
  investment_code: string | null;
  quantity: number;
  average_price: number;
  invested_value: number;
  current_value: number | null;
  pnl: number | null;
  pnl_pct: number | null;
  broker: string | null;
  balance_as_of: string | null;
}

export interface TypeSummary {
  holding_type: string;
  label: string;
  count: number;
  invested: number;
  current: number;
  pnl: number | null;
  pnl_pct: number | null;
  tracks_returns: boolean;
  last_synced: string | null;
  last_synced_at: string | null;
}

export interface PortfolioSummary {
  total_invested: number;
  total_current: number;
  total_pnl: number;
  total_pnl_pct: number;
  last_synced: string | null;
  last_synced_at: string | null;
  by_type: TypeSummary[];
  holdings: InvestmentHolding[];
}

export interface SyncResult {
  created: number;
  updated: number;
  skipped: number;
  as_of: string;
  total_invested: number;
  total_current: number;
  total_pnl: number;
}

export interface PPFStatementSyncResult {
  created: number;
  updated: number;
  rows_synced: number;
  as_of: string;
  closing_balance: number;
}

export interface CategorySpend {
  category: string;
  total: string;
  txn_count: number;
  user_set_count: number;
  pct: number;
  prev_total: string;
}

export interface SpendSummary {
  month: string;
  total_spend: string;
  total_income: string;
  prev_total_spend: string;
  prev_total_income: string;
  daily_spend: DailySpend[];
  prev_daily_spend: DailySpend[];
  provisional_count: number;
  provisional_spend: string;
  uncategorized_count: number;
  auto_cat_count: number;
  user_cat_count: number;
  review_count: number;
  categories: CategorySpend[];
  income_categories: CategorySpend[];
}

export interface CategoryRule {
  id: string;
  person_id: string | null;
  source: "seed" | "user" | "learned";
  pattern: string;
  pattern_type: "contains" | "exact" | "regex";
  merchant_clean: string | null;
  category: string;
  subcategory: string | null;
  priority: number;
  is_active: boolean;
  hit_count: number;
  last_matched_at: string | null;
  created_at: string;
}

// Fields a client can actually set — server manages id/created_at, and
// person_id/source/hit_count/last_matched_at are derived (owner + provenance
// + telemetry), never client-supplied.
export type CategoryRuleWritable = Omit<
  CategoryRule,
  "id" | "created_at" | "person_id" | "source" | "hit_count" | "last_matched_at"
>;

export interface ApplyResult {
  rules_applied: number;
  llm_applied: number;
  total_updated: number;
  llm_skipped_reason: string | null;
}

export interface SMSStatus {
  configured: boolean;
  has_token: boolean;
}

export type BillDisplayStatus =
  | "overdue" | "due_soon" | "upcoming" | "paid" | "dismissed";

export type BillCategory =
  | "credit_card" | "electricity" | "gas" | "wifi" | "mobile" | "subscription" | "other";

export interface Bill {
  id: string;
  kind: string;                 // "cc_statement" | "utility" | "subscription"
  category: string | null;      // finer-grained than kind — see BillCategory
  biller: string;
  account_id: string | null;
  amount_due: string;
  min_due: string | null;
  due_date: string;
  statement_period: string | null;
  status: string;               // "open" | "paid" | "dismissed"
  display_status: BillDisplayStatus;
  days_until_due: number;       // negative if overdue
  source: string;
  paid_txn_id: string | null;
  paid_at: string | null;
  // Only meaningful when status="paid": "bank_transaction" | "amazon_pay" | "manual".
  paid_via: string | null;
  updated_at: string;
}

export interface BillDigest {
  text: string | null;
}

export interface BillsSummary {
  open_count: number;
  overdue_count: number;
  due_soon_count: number;
  overdue_total: string;
  due_soon_total: string;
}

export type DataQuality = "verified" | "stale" | "missing";

export interface AccountReconciliation {
  holding_id: string;
  nickname: string;
  institution: string | null;
  opening_balance: string | null;
  opening_as_of: string | null;
  opening_quality: DataQuality;
  closing_balance: string | null;
  closing_as_of: string | null;
  closing_quality: DataQuality;
  delta: string | null;
}

export interface SuspiciousTransfer {
  id: string;
  txn_date: string;
  description_raw: string;
  amount: string;
  account_nickname: string;
}

export interface ReconciliationSummary {
  period_from: string;
  period_to: string;
  income: string;
  spend: string;
  net_savings: string;
  investment_outflow: string;
  cc_payment_outflow: string;
  counterparty_net: string;
  expected_delta_cash: string;
  actual_delta_cash: string | null;
  is_partial: boolean;
  residual: string | null;
  accounts: AccountReconciliation[];
  suspicious_transfers: SuspiciousTransfer[];
}

export interface GrowwStatus {
  configured: boolean;
  last_synced_at: string | null;
  holdings_count: number;
}

export interface MFCentralStatus {
  configured: boolean;
  pan_masked: string | null;
  last_synced_at: string | null;
  holdings_count: number;
  // Whether a Bearer token harvested from the mobile app's WebView login is
  // currently on file — this card can set/reset PAN + security answer, but
  // the actual login session can only be established via the mobile app.
  token_connected: boolean;
}

export interface ZerodhaStatus {
  configured: boolean;
  token_connected: boolean;
  last_synced_at: string | null;
  holdings_count: number;
}

export interface ZerodhaSyncResult extends SyncResult {
  stocks_count: number;
  mf_count: number;
}
