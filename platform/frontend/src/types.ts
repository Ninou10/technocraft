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
  // priority after the operators' feedback (backend app/feedback.py): severity = adjusted, severity_base = trained model
  severity_base?: number; adjustment?: number; feedback_n?: number; adjustable?: boolean;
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
  /** engine incident of this episode (round 3): INC-… for a network incident member, else the episode id */
  incident_id?: string;
  // round 3 engine + priority score (ai_engine/models/priority.py, catalog.py)
  subtype?: string;
  severity?: number;            // priority 0-100 (the queue order)
  priority_rank?: number;
  priority_reason?: string;     // channel_outage | contactless_cap | food_limit | network_member | floor | learned
  priority_drivers?: string[];
  catalog_id?: string;          // ID in the team's anomaly list, e.g. N4
  catalog_type?: string;
  recurrence?: string;
};

/** One item of the priority queue (GET /api/queue): a network incident, a merchant episode or a rule anomaly. */
export type QueueItem = {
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
  rule: boolean;               // contactless cap / food limit: ranked here, never in the submission
  catalog_id: string;
  merchant_ids: string[];
};
export type QueueItemDetail = QueueItem & {
  members: { merchant_id: string; date: string; category: string; episode_id: string; anomaly_subtype: string;
    criticality: string; severity: number; explanation: string }[];
};

/** Next best action for a queue item (GET /api/recommendations, contract frozen 28 Nov 2026). */
export type RecStatus = "OPEN" | "RECOVERING" | "RESOLVED" | "STILL_FAILING";
export type Rec = {
  item_id: string;                 // Incident.id (INC-…, MER-…-E…, RULE-…) or LIFE-MER-… (life cycle)
  rank: number | null;          // null for LIFE- (life cycle) items
  kind: "network" | "merchant" | "rule" | "churn" | "onboarding";
  action_id: string;
  action: string;
  owner: "satim_ops" | "acquiring_bank" | "merchant_relations" | "analyst";
  owner_label: string;
  level: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  contact: "phone" | "email" | "daily_list" | "digest";
  ack_minutes: number | null;
  act_minutes: number | null;
  deadline_label: string;
  escalation: string;
  verify_first: boolean;
  reasons: string[];
  message: string;
  resolved_when: string;
  status: RecStatus;
  normal_days_after: number;
  dzd_per_hour: number;
  similar: { n: number; median_days: number } | null;   // past episodes of the same type and how long they lasted
  // learned diagnosis (adnane, branch smart-recs; null on RULE- / NET- / LIFE- cards). Field names frozen 28 Nov.
  diagnosis?: Diagnosis | null;
  expected_days?: number | null;
  wait_cost_dzd?: number | null;
  continues?: string | null;
  merchant_ids?: string[];
  start_date?: string;
  end_date?: string;
  covers?: string[];           // grouped card (e.g. contactless per merchant): the queue item ids it stands for
  // operator loop (POST /api/recommendations/{id}/state): who did what; recovery itself stays data-only
  operator_state?: OperatorState;
  operator?: string | null;
  operator_at?: string | null;
  operator_note?: string | null;
  history?: { state: string; user: string; at: string; note: string | null }[];
  escalate?: { needed: boolean; reason: string | null };
};
export type OperatorState = "NEW" | "ACKNOWLEDGED" | "DONE" | "NOT_USEFUL";
export type OperatorAction = "ack" | "done" | "not_useful" | "reopen";

export type Overview = {
  period: Period;
  previous_period: Period | null;
  kpis: Kpis;
  previous_kpis: Kpis | null;
  anomalies: { episodes: number; by_criticality: Record<string, number>; merchants_affected: number; merchant_days: number; anomalous_days: number };
  trend: { date: string; transactions: number; rejection_rate: number; anomalies: number }[];
  by_channel: BreakdownRow[];
  by_category: BreakdownRow[];
  priority: Episode[];
};

export type Page<T> = { period: Period; total: number; page: number; page_size: number; items: T[] };
/** Anomalies per criticality level under the list's filters, shares adding up to 100 (GET /api/anomalies). */
export type LevelShare = { level: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW"; count: number; share_pct: number };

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
  checks?: string[];            // what the engine checked before alerting (translated)
  contributing_factors: string[];
  indicators: Indicator[];
  model: { statistical: number; logistic: number; autoencoder: number; unusual_features: string[]; reference: string };
  days: { date: string; score: number; severity?: number; criticality?: string; anomaly_type: string; type_label: string;
    explanation: string; impact_dzd: number }[];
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
  lifecycle?: string;           // CHURN_RISK (N11) | NEW_MERCHANT_PROFILE (N3), info only
  lifecycle_status?: string;
  lifecycle_detail?: string;
};

export type MerchantDetail = {
  merchant: { id: string; category: string; first_date: string | null; last_date: string | null; lifecycle?: string;
    lifecycle_status?: string; lifecycle_detail?: string };
  period: Period;
  kpis: Kpis;
  daily: (ContextDay & { value: number; anomaly_type: string; criticality: string; episode_id: string })[];
  by_channel: BreakdownRow[];
  episodes: Episode[];
};

export type TransactionRow = {
  id: number;
  ts: string;
  source?: "file" | "live";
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

export type Evidence = {
  feature: string; value: string; date: string; affected: number; population: number; affected_rate: number;
  others_affected: number; others: number; others_rate: number | null; expected_rate: number; lift: number;
  chance: number; chance_text: string;
};
export type IncidentMerchant = {
  merchant_id: string; category: string; dates: string[]; anomaly_types: string[]; criticality: string;
  payments_at_risk: number; unusual_value: number; explanation: string; criticality_label?: string;
};
export type NearMiss = { merchant_id: string; date: string; category: string; evidence: number; chance_text: string };
export type ChannelTimeline = {
  channel: string; usual: { payments_per_day: number; rejection_rate: number | null };
  days: { date: string; payments: number; rejection_rate: number | null }[];
};
export type IncidentText = { what: string; pattern: string; channel: string; impact: string; near_misses: string; action: string };
export type Incident = {
  id: string; rank: number; kind: "channel" | "category" | "network" | "isolated"; grouped: boolean; title: string;
  start: string; end: string; dates: string[]; family: string; channel: string | null; channel_key: string | null;
  mode: string | null; n_merchants: number; n_merchant_days: number; payments_at_risk: number; unusual_value: number;
  criticality: string; criticality_label?: string; owner: string; first_step: string; evidence: Evidence | null;
  merchant_ids?: string[]; merchants?: IncidentMerchant[]; near_misses?: NearMiss[];
  timeline?: ChannelTimeline | null; text?: IncidentText;
};
export type IncidentList = { period: { start: string; end: string }; base_rate: number; items: Incident[] };
export type ReportSummary = {
  id: number; kind: "period" | "incident"; title: string; dataset: string; created_by: string; created_at: string;
  lang?: "en" | "fr"; scope: { start: string; end: string; category: string | null; incident_id: string | null };
};
/** Clusters of detected anomalies with a shared pattern (GET /api/clusters, AI engine clustering model). */
export type ClusterItem = {
  id: string; rank: number; title: string; start: string; end: string; criticality: string; n_merchants: number;
  n_anomalies: number; payments_at_risk: number; unusual_value: number; owner: string; summary: string;
  shared: { label: string; value: string; share: number }[]; chance_text: string;
};
export type ClusterList = {
  period: { start: string; end: string };
  summary: { anomalies: number; clustered: number; single: number; clusters: number };
  items: ClusterItem[];
};
export type ReportSection = { key: string; title: string; paragraphs: string[]; bullets: string[];
  table: { columns: string[]; rows: string[][] } | null };
export type ReportContent = {
  id: number; kind: "period" | "incident" | "cluster"; sections?: ReportSection[]; lang?: "en" | "fr"; title: string; created_by: string; created_at: string; generated_at: string;
  dataset: string; period: { start: string; end: string }; category?: string | null; base_rate: number;
  summary?: string[]; key_figures?: Record<string, number>; incidents?: Incident[]; isolated?: Incident[];
  incident?: Incident; method?: string[]; limits: string[];
};
// business rules beside the engine (/api/rules, round 3)
export type RuleAlert = { merchant_id: string; date: string; rule: string; n: number; criticality: string; severity: number;
  catalog_id: string; catalog_type: string; detail: string };

export type RulesPage = Page<RuleAlert> & {
  by_rule: Record<string, number>;
  findings: { rule: string; share: number; payments: number; merchants: number; text: string }[];
};

export type Diagnosis = {
  cause: string;
  cause_label: string;
  confidence: number;               // 0-1
  uncertain: boolean;               // confidence < 0.5
  uncertain_label?: string | null;
  evidence: string[];
  alternatives: { cause: string; cause_label: string; confidence: number }[];
  suggested_action_id?: string | null;
  suggested_action?: string | null;
  suggested_owner?: string | null;
  suggested_owner_label?: string | null;
  learned_from?: string | null;
};
