export type Role = "user" | "admin";
export type Theme = "system" | "light" | "dark";
export type TxnStatus = "PENDING" | "COMPLETED" | "UNKNOWN" | "FAILED" | "REVERSED";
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
  fraud_flagged?: boolean | null;
  fraud_reasons?: string | null;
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
