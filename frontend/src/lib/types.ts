export type Role = "user" | "admin" | "fraud_analyst";
export type Theme = "system" | "light" | "dark";
export type TxnStatus =
  | "INITIATED"
  | "VALIDATING"
  | "PENDING"
  | "PROCESSING"
  | "UNKNOWN"
  | "ON_HOLD"
  | "COMPLETED"
  | "FAILED"
  | "REVERSED"
  | "CANCELLED"
  | "REFUND_PENDING"
  | "REFUNDED";
export type TxnKind = "TRANSFER" | "TOP_UP" | "PAYOUT";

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
  // The fraud check, for the payer and staff. The score is for staff only.
  risk_band?: RiskBand | null;
  risk_action?: RiskAction | null;
  hold_until?: string | null;
  risk_score?: number | null;
}

export type RiskBand = "low" | "medium" | "high" | "critical";
export type RiskAction = "approve" | "verify" | "hold" | "review";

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

// --- money insights ---------------------------------------------------------------

export interface CategoryTotal {
  category: string;
  cents: number;
  count: number;
}

export interface InsightRow {
  id: number;
  reference: string;
  date: string;
  direction: "in" | "out";
  amount_cents: number;
  counterparty: string;
  status: TxnStatus;
  category: string;
  description: string | null;
}

export interface Budget {
  id: number;
  category: string;
  label: string;
  budget_cents: number;
  spent_cents: number;
  remaining_cents: number;
  used_percent: number;
  state: "ok" | "warning" | "over";
  projected_cents: number;
}

export interface Recurring {
  payee: string;
  handle: string | null;
  category: string;
  typical_cents: number;
  count: number;
  cadence: "weekly" | "fortnightly" | "monthly";
  last_at: string;
  next_expected_at: string;
}

export interface Unusual {
  kind: "category" | "payment";
  text: string;
  cents: number;
  usual_cents: number;
  category?: string;
  reference?: string;
  transaction_id?: number;
}

export interface Insights {
  month: string;
  label: string;
  spent_cents: number;
  income_cents: number;
  demo_funds_cents: number;
  payments_out: number;
  failed_out: number;
  categories: CategoryTotal[];
  largest: InsightRow[];
  series: { month: string; label: string; spent_cents: number; income_cents: number; categories: Record<string, number> }[];
  budgets: Budget[];
  recurring: Recurring[];
  unusual: Unusual[];
}

export interface Categories {
  categories: string[];
  custom: string[];
}

// --- balance history, health and goals ---------------------------------------------

export type HistoryRange = "1d" | "1w" | "1m" | "3m" | "1y";

export interface BalanceHistory {
  range: HistoryRange;
  points: { at: string; balance_cents: number }[];
  change_cents: number;
  in_cents: number;
  out_cents: number;
}

export interface ActivityDay {
  date: string;
  count: number;
  cents: number;
}

export interface Health {
  score: number | null;
  days: number;
  parts: { key: string; label: string; weight: number; score: number; detail: string }[];
}

export interface Goal {
  id: number;
  name: string;
  target_cents: number;
  target_date: string;
  saved_cents: number;
  percent: number;
  days_left: number;
  weekly_cents: number;
  created_at: string;
}

// --- fraud monitoring ---------------------------------------------------------------

export interface RiskReason {
  feature: string;
  text: string;
  impact: number;
  source: "model" | "rule" | "anomaly";
}

export interface Assessment {
  score: number;
  band: RiskBand;
  action: RiskAction;
  mode: "hybrid" | "rules_only";
  model_version: string | null;
  probability: number | null;
  anomaly_percentile: number | null;
  rule_hits: string[];
  reasons: RiskReason[];
  created_at: string;
  features?: Record<string, number | string | null>;
}

export interface FraudAlert {
  transaction: Txn;
  assessment: Assessment;
  hold_until: string | null;
}

export interface FraudOverview {
  window_days: number;
  monitored: number;
  flagged: number;
  flagged_share: number;
  by_band: Record<RiskBand, number>;
  by_action: Record<string, number>;
  by_mode: Record<string, number>;
  held_now: Record<"verify" | "hold" | "review", number>;
  decisions: Record<string, number>;
  score_histogram: { from: number; to: number; count: number }[];
  trend: { date: string; monitored: number; flagged: number }[];
  model_version: string | null;
}

export interface FraudReviewEntry {
  transaction_id?: number;
  reference?: string;
  amount_cents?: number;
  decision: string;
  actor: string;
  actor_name: string | null;
  note: string | null;
  at: string;
}

export interface FraudCase {
  transaction: Txn;
  assessment: Assessment | null;
  hold_until: string | null;
  reviews: FraudReviewEntry[];
  timeline: TimelineEntry[];
  payer_since: string | null;
  payer_recent: Txn[];
}

export interface BinaryMetrics {
  precision: number;
  recall: number;
  f1: number;
  false_positive_rate: number;
  confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
}

export interface ModelCard {
  loaded: boolean;
  mode: "hybrid" | "rules_only";
  reason?: string;
  bands: Record<RiskBand, [number, number]>;
  actions: Record<RiskBand, RiskAction>;
  rule_points: number;
  screening_enabled: boolean;
  assessments_total: number;
  version?: string;
  created_at?: string;
  synthetic_data?: boolean;
  dataset?: { rows: number; fraud_share: number; generator_seed?: number; sha256?: string };
  splits?: Record<string, { rows: number; fraud: number; from: string; to: string }>;
  classifier?: { type: string; params: Record<string, number> | null };
  calibration?: string;
  anomaly_model?: { type: string; n_estimators: number };
  weights?: { model: number; anomaly: number };
  features?: string[];
  metrics?: {
    note?: string;
    test_rows: number;
    test_fraud: number;
    classifier: BinaryMetrics & { roc_auc: number; pr_auc: number; threshold: number };
    isolation_forest: { roc_auc: number; pr_auc: number; note?: string };
    rules_only: BinaryMetrics;
    hybrid_score: {
      roc_auc: number;
      pr_auc: number;
      flag_at_31_medium_or_above: BinaryMetrics;
      flag_at_61_high_or_above: BinaryMetrics;
      bands: Record<RiskBand, { payments: number; fraud: number; fraud_rate: number }>;
    };
    feature_importance: { method: string; mean_abs_shap: Record<string, number> };
  };
}

// --- the assistant ------------------------------------------------------------------

export type AssistantCard =
  | { type: "balance"; available_cents: number; held_cents: number }
  | { type: "stat" | "compare"; title: string; items: { label: string; cents: number }[] }
  | { type: "summary"; title: string; items: { label: string; cents: number }[]; categories: { category: string; cents: number }[] }
  | { type: "categories"; title: string; items: { category: string; cents: number }[] }
  | { type: "transactions"; title: string; rows: { id: number; reference: string; date: string; direction: "in" | "out"; amount_cents: number; counterparty: string; status: TxnStatus }[] }
  | { type: "budgets"; items: Budget[] };

export interface ChatMessage {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  cards: AssistantCard[];
  model: string | null;
  corrected: boolean;
  notice: string | null;
  tools: string[];
  created_at?: string;
}

export interface Conversation {
  id: number;
  title: string;
  updated_at: string;
  messages: number;
}

export interface ConversationDetail {
  id: number;
  title: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface ModelList {
  provider: string;
  default: string | null;
  available: boolean;
  problem: string | null;
  models: { id: string; provider: string; name: string }[];
}

// --- businesses, checkout and developers ----------------------------------------------

export interface Merchant {
  id: string;
  name: string;
  handle: string;
  category: string;
  website: string | null;
  support_email: string | null;
  status: "active" | "suspended";
  created_at: string;
}

export interface MerchantFigures {
  days: number;
  available_cents: number;
  held_cents: number;
  settled_cents: number;
  gross_cents: number;
  refunded_cents: number;
  net_cents: number;
  sales: number;
  failed: number;
  pending: number;
  average_cents: number | null;
  daily: { date: string; cents: number }[];
  checkouts: Record<IntentStatus, number>;
}

export type IntentStatus = "requires_payment" | "processing" | "succeeded" | "refunded" | "canceled";

export interface MerchantPayments {
  items: { transaction: Txn; payment_intent: string | null; order_ref: string | null }[];
  total: number;
  page: number;
  page_size: number;
}

export interface PaymentLink {
  id: string;
  title: string;
  amount_cents: number;
  active: boolean;
  url: string;
  paid_count: number;
  created_at: string;
}

export interface MerchantKey {
  id: number;
  name: string;
  hint: string;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  usable: boolean;
  /** Only in the reply that creates the key. */
  secret?: string;
}

export interface WebhookEndpoint {
  id: string;
  url: string;
  events: string[];
  active: boolean;
  created_at: string;
}

export interface WebhookEvent {
  id: string;
  type: string;
  created_at: string;
  payload: Record<string, unknown>;
  deliveries: {
    id: number;
    endpoint_id: string;
    url: string;
    status: "pending" | "succeeded" | "failed";
    attempts: number;
    next_attempt_at: string | null;
    delivered_at: string | null;
    log: { attempt: number; response_status: number | null; error: string | null; duration_ms: number; created_at: string }[];
  }[];
}

export interface ApiErrorEntry {
  id: number;
  method: string;
  path: string;
  status: number;
  message: string;
  request_id: string | null;
  created_at: string;
}

export interface Checkout {
  id: string;
  merchant_name: string;
  merchant_handle: string;
  merchant_website: string | null;
  support_email: string | null;
  amount_cents: number;
  description: string | null;
  status: IntentStatus;
  expired: boolean;
  available: boolean;
  expires_at: string;
  last_error: string | null;
  success_url: string | null;
  cancel_url: string | null;
}

export interface PublicLink {
  id: string;
  title: string;
  amount_cents: number;
  merchant_name: string;
  merchant_handle: string;
  available: boolean;
}

export interface AdminOverview {
  users: number;
  suspended_users: number;
  wallets: number;
  active_wallets: number;
  volume_cents: number;
  completed: number;
  failed: number;
  pending: number;
  refunded: number;
  fraud_alerts: number;
  fraud_waiting: number;
  merchants: number;
  suspended_merchants: number;
  webhooks_failed: number;
  reconciliation: Record<string, number>;
}

export interface AdminUser {
  id: number;
  email: string;
  full_name: string;
  handle: string | null;
  role: Role;
  balance_cents: number;
  held_cents: number;
  created_at: string;
  suspended_at: string | null;
  suspended_reason: string | null;
  can_suspend: boolean;
}

export interface AdminMerchant {
  id: string;
  name: string;
  handle: string;
  category: string | null;
  owner_email: string;
  status: "active" | "suspended";
  balance_cents: number;
  sales: number;
  sales_cents: number;
  created_at: string;
}
