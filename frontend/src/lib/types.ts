export type Role = "user" | "admin";
export type Theme = "system" | "light" | "dark";
export type TxnStatus =
  | "INITIATED"
  | "VALIDATING"
  | "PENDING"
  | "PROCESSING"
  | "UNKNOWN"
  | "COMPLETED"
  | "FAILED"
  | "REVERSED"
  | "CANCELLED"
  | "REFUND_PENDING"
  | "REFUNDED";
export type TxnKind = "TRANSFER" | "TOP_UP";

export interface Me {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  handle: string;
  account_id: number;
  has_pin: boolean;
  theme: Theme;
  notify_payments: boolean;
  notify_security: boolean;
  notify_product: boolean;
  created_at: string;
}

export interface TokenOut {
  access_token: string;
  expires_in: number;
  user: Me;
}

export interface Party {
  name: string;
  handle: string | null;
}

export interface Txn {
  id: number;
  reference: string;
  kind: TxnKind;
  status: TxnStatus;
  direction: "in" | "out";
  amount_cents: number;
  description: string | null;
  counterparty: Party;
  sender: Party;
  recipient: Party;
  attempts: number;
  created_at: string;
  updated_at: string | null;
  failure_reason: string | null;
  /** True when you received this payment and can still give it back. */
  can_refund: boolean;
  // Admins only:
  fraud_flagged?: boolean | null;
  fraud_reasons?: string | null;
  needs_review?: boolean | null;
  reconcile_attempts?: number | null;
  next_check_at?: string | null;
}

export interface TimelineEntry {
  status: TxnStatus;
  previous_status: TxnStatus | null;
  reason: string | null;
  actor: string;
  at: string;
}

export interface Wallet {
  account_id: number;
  handle: string;
  display_name: string;
  balance_cents: number;
  held_cents: number;
}

export interface Summary {
  balance_cents: number;
  held_cents: number;
  received_cents: number;
  sent_cents: number;
  topped_up_cents: number;
  month_spent_cents: number;
  completed_count: number;
  failed_count: number;
  in_progress_count: number;
  months: { month: string; money_in_cents: number; money_out_cents: number }[];
  days: { date: string; spent_cents: number }[];
  recent: Txn[];
}

export interface TxnPage {
  items: Txn[];
  total: number;
  page: number;
  page_size: number;
}

export interface Recipient {
  handle: string;
  display_name: string;
  kind: "PERSONAL" | "MERCHANT";
  is_self: boolean;
}

export interface Beneficiary {
  id: number;
  handle: string;
  display_name: string;
  nickname: string;
  created_at: string;
  last_used_at: string | null;
}

export interface RecentPayee {
  handle: string;
  display_name: string;
  last_paid_at: string;
}

export interface AppNotification {
  id: number;
  kind: string;
  title: string;
  body: string;
  transaction_id: number | null;
  created_at: string;
  read: boolean;
}

export interface NotificationPage {
  items: AppNotification[];
  unread: number;
  next_before_id: number | null;
}

// --- administration ---------------------------------------------------------------

export interface Check {
  transaction_id: number;
  reference: string | null;
  attempt: number;
  bank_status: string;
  outcome: string;
  actor: string;
  note: string | null;
  next_attempt_at: string | null;
  created_at: string;
}

export interface Reconciliation {
  counts: Record<string, number>;
  held: Txn[];
  recent_checks: Check[];
}

export interface JournalLine {
  account: string;
  account_name: string;
  side: "debit" | "credit";
  amount_cents: number;
}

export interface Journal {
  reference: string;
  kind: string;
  created_at: string;
  reverses: string | null;
  entries: JournalLine[];
}

export interface AdminTxnDetail {
  transaction: Txn;
  timeline: TimelineEntry[];
  journals: Journal[];
  checks: Check[];
  bank: { scenario: string; booked: boolean; first_contact_at: string; settles_at: string | null } | null;
}

export interface LedgerReport {
  balanced: boolean;
  journals: number;
  total_debits_cents: number;
  total_credits_cents: number;
  cash_cents: number;
  settlement_cents: number;
  owed_to_wallets_cents: number;
  unbalanced_journals: string[];
  account_mismatches: string[];
  wallet_mismatches: string[];
  hold_mismatches: string[];
}

export interface DeadLetter {
  id: number;
  consumer: string;
  topic: string;
  event_id: string | null;
  error: string;
  attempts: number;
  created_at: string;
  last_retry_at: string | null;
  resolved_at: string | null;
}

export interface AuditEntry {
  id: number;
  actor: string | null;
  action: string;
  outcome: string;
  target_type: string | null;
  target_id: string | null;
  ip: string | null;
  request_id: string | null;
  details: string | null;
  created_at: string;
}

export interface AuditPage {
  items: AuditEntry[];
  next_before_id: number | null;
}

export interface SystemStatus {
  database: string;
  store: string;
  event_bus: string;
  jobs_in_process: boolean;
  outbox: Record<"waiting" | "retrying" | "parked" | "published", number>;
  dead_letters_open: number;
  reconciliation: Record<string, number>;
  jobs: Record<string, { last: { outcome: string; at: string; seconds: number } | null; failures_today: number; every_seconds: number }>;
}
