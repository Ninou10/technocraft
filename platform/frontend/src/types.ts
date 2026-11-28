export type Period = { start: string; end: string };

export type Meta = {
  dataset: string | null;
  categories: string[];
  channels: string[];
  statuses: string[];
  merchants: string[];
  date_min: string | null;
  date_max: string | null;
  monitoring_start: string | null;
  anomaly_types: Record<string, string>;
  criticality_levels: string[];
  data_ready: boolean;
  pipeline_running: boolean;
  last_run: { status: string; finished_at: string | null; dataset: string } | null;
};

export type Kpis = {
  transactions: number;
  value: number;
  declined: number;
  rejection_rate: number;
  cancellation_rate: number;
  active_merchants: number;
};

export type BreakdownRow = { key: string; transactions: number; value: number; rejection_rate: number };

export type Episode = {
  id: string;
  merchant_id: string;
  category: string;
  start_date: string;
  end_date: string;
  n_days: number;
  anomaly_type: string;
  type_label: string;
  criticality: string;
  peak_date: string;
  score: number;
  impact_dzd: number;
  explanation: string;
  network_channel: string;
  network_merchants: number;
  period: string;
  subtype: string;
  /** priority score 0-100, computed after detection (ai_engine/models/priority.py); also the queue order */
  severity: number;
  priority_rank: number;
  priority_reason: string;
  priority_drivers: string[];
  /** ID and name in the team's anomaly list (docs/anomaly_types/README.md), e.g. N4 CHANNEL_SILENT */
  catalog_id: string;
  catalog_type: string;
  recurrence: string;
  incident_id: string;
};

export type Incident = {
  id: string;
  rank: number;
  start_date: string;
  end_date: string;
  merchants: number;
  days: number;
  anomaly_type: string;
  type_label: string;
  criticality: string;
  severity: number;
  impact_dzd: number;
  root_cause: string;
  first_action: string;
  shared: boolean;
  /** a rule anomaly (contactless cap, food limit): ranked in the queue, never in the submission */
  rule: boolean;
  catalog_id: string;
  merchant_ids: string[];
};

export type IncidentDetail = Incident & {
  members: { merchant_id: string; date: string; category: string; episode_id: string; anomaly_subtype: string;
    criticality: string; severity: number; explanation: string }[];
};

export type RuleAlert = { merchant_id: string; date: string; rule: string; n: number; criticality: string; severity: number;
  catalog_id: string; catalog_type: string; detail: string };

export type RulesPage = Page<RuleAlert> & {
  by_rule: Record<string, number>;
  findings: { rule: string; share: number; payments: number; merchants: number; text: string }[];
};

export type Overview = {
  period: Period;
  previous_period: Period;
  kpis: Kpis;
  previous_kpis: Kpis;
  anomalies: { episodes: number; by_criticality: Record<string, number>; merchants_affected: number; merchant_days: number; anomalous_days: number };
  trend: { date: string; transactions: number; rejection_rate: number; anomalies: number }[];
  by_channel: BreakdownRow[];
  by_category: BreakdownRow[];
  priority: Episode[];
};

export type Page<T> = { period: Period; total: number; page: number; page_size: number; items: T[] };

export type Indicator = { key: string; label: string; observed: number | null; reference: number | null; unit: string; primary: boolean };

export type ContextDay = {
  date: string;
  transactions: number;
  expected: number | null;
  rejection_rate: number | null;
  reference_rejection_rate: number | null;
  is_anomaly: boolean;
  score: number;
};

export type AnomalyDetail = Episode & {
  contributing_factors: string[];
  checks: string[];
  indicators: Indicator[];
  model: { statistical: number; logistic: number; autoencoder: number; unusual_features: string[]; reference: string };
  days: { date: string; score: number; severity: number; criticality: string; anomaly_type: string; type_label: string; explanation: string; impact_dzd: number }[];
  context: ContextDay[];
};

export type MerchantRow = {
  id: string;
  category: string;
  first_date: string;
  transactions: number;
  value: number;
  rejection_rate: number;
  episodes: number;
  worst_criticality: string | null;
  last_anomaly: string | null;
  anomaly_on_last_day: boolean;
  /** life cycle watch (info only): CHURN_RISK (N11) or NEW_MERCHANT_PROFILE (N3) */
  lifecycle: string;
  lifecycle_status: string;
  lifecycle_detail: string;
};

export type MerchantDetail = {
  merchant: { id: string; category: string; first_date: string; last_date: string; lifecycle: string;
    lifecycle_status: string; lifecycle_detail: string };
  period: Period;
  kpis: Kpis;
  daily: (ContextDay & { value: number; anomaly_type: string; criticality: string; episode_id: string })[];
  by_channel: BreakdownRow[];
  episodes: Episode[];
};

export type TransactionRow = {
  id: number;
  ts: string;
  merchant_id: string;
  category: string;
  channel: string;
  status: string;
  amount: number | null;
};

export type Run = {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: string;
  triggered_by: string;
  n_transactions: number;
  n_merchant_days: number;
  n_anomaly_days: number;
  n_episodes: number;
  monitoring_start: string | null;
  dataset: string;
  message: string;
};

export type Dataset = {
  id: number;
  filename: string;
  uploaded_by: string;
  uploaded_at: string;
  rows: number;
  merchants: number;
  date_min: string;
  date_max: string;
  is_active: boolean;
};