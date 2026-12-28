// ─── Type Definitions ────────────────────────────────────────────────────────

export interface CostBreakdownItem {
  name: string;
  credits: number;
  cost_usd: number;
  pct_of_total: number;
}

export interface AnomalyResponse {
  id: number;
  detected_at: string;
  anomaly_type: string;
  warehouse_name: string;
  severity: string;
  description: string;
  llm_explanation: string;
}

export interface DashboardSummary {
  total_credits_7d: number;
  total_cost_7d: number;
  total_credits_30d: number;
  total_cost_30d: number;
  top_warehouses: CostBreakdownItem[];
  top_users: CostBreakdownItem[];
  recent_anomalies: AnomalyResponse[];
  last_synced: string | null;
  query_count_7d: number;
}

export interface QueryRecord {
  query_id: string;
  warehouse_name: string;
  user_name: string;
  role_name: string;
  execution_time_ms: number;
  bytes_scanned: number;
  credits_used: number;
  start_time: string;
  end_time: string;
  query_text_preview: string;
  query_tag: string;
  dbt_model: string | null;
  status: string;
}

export interface DbtModelAgg {
  dbt_model: string;
  total_credits: number;
  total_cost_usd: number;
  query_count: number;
  avg_execution_ms: number;
}

export interface WarehouseAgg {
  warehouse_name: string;
  total_credits: number;
  total_cost_usd: number;
  query_count: number;
  avg_execution_ms: number;
}

export interface WarehouseMetric {
  warehouse_name: string;
  date: string;
  credits_used: number;
  cost_usd: number;
}

export interface ReportResponse {
  id: number;
  generated_at: string;
  period_start: string;
  period_end: string;
  summary_text: string;
  details_json: unknown;
}

export interface SettingsResponse {
  llm_provider: string;
  llm_model: string;
  llm_base_url: string;
  llm_api_key_set: boolean;
  snowflake_account: string;
  snowflake_user: string;
  snowflake_warehouse: string;
  snowflake_database: string;
  snowflake_role: string;
  snowflake_password_set: boolean;
  slack_webhook_url_set: boolean;
  email_recipients: string[];
  email_smtp_host: string;
  email_smtp_port: number;
  email_smtp_user: string;
  credits_per_dollar: number;
  schedule_cron: string;
  sync_cron: string;
  snowflake_query_limit: number;
  alert_threshold_multiplier: number;
}

export interface SyncStatus {
  status: string;
  last_run_at: string | null;
  last_error: string | null;
  rows_synced: number;
}

export interface SchedulerJob {
  job_id: string;
  name: string;
  next_run_time: string | null;
  trigger_description: string;
}

// ─── Account selection ────────────────────────────────────────────────────────

const ACCOUNT_KEY = 'frostwatch.account';

/** The Snowflake account picked in the UI, or null for the install's first account. */
export function getSelectedAccount(): string | null {
  try {
    return localStorage.getItem(ACCOUNT_KEY);
  } catch {
    return null;
  }
}

export function setSelectedAccount(name: string | null): void {
  try {
    if (name) localStorage.setItem(ACCOUNT_KEY, name);
    else localStorage.removeItem(ACCOUNT_KEY);
  } catch {
    // storage unavailable (private mode): the default account is used
  }
}

/** Add the selected account to a plain link, such as the shareable report. */
export function withAccount(url: string): string {
  const account = getSelectedAccount();
  if (!account) return url;
  return `${url}${url.includes('?') ? '&' : '?'}account=${encodeURIComponent(account)}`;
}

// ─── HTTP Helper ──────────────────────────────────────────────────────────────

export const UNAUTHORIZED_EVENT = 'frostwatch:unauthorized';

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const account = getSelectedAccount();
  const res = await fetch(`/api${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(account ? { 'X-FrostWatch-Account': account } : {}),
      ...options?.headers,
    },
  });

  if (res.status === 401 && !path.startsWith('/auth/')) {
    // Signed out, or the access token changed: show the sign-in screen.
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }

  if (!res.ok) {
    let message = `HTTP ${res.status}: ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) message = body.detail;
      else if (body?.message) message = body.message;
    } catch {
      // use default message
    }
    throw new Error(message);
  }

  // Handle 204 No Content
  if (res.status === 204) return undefined as T;

  return res.json() as Promise<T>;
}

// ─── API Functions ────────────────────────────────────────────────────────────

export const getDashboard = (): Promise<DashboardSummary> =>
  request<DashboardSummary>('/dashboard');

export const getQueries = (params: { days?: number; limit?: number } = {}): Promise<QueryRecord[]> => {
  const qs = new URLSearchParams();
  if (params.days) qs.set('days', String(params.days));
  if (params.limit) qs.set('limit', String(params.limit));
  return request<QueryRecord[]>(`/queries?${qs}`);
};

export const getWarehouses = (params: { days?: number } = {}): Promise<WarehouseAgg[]> => {
  const qs = new URLSearchParams();
  if (params.days) qs.set('days', String(params.days));
  return request<WarehouseAgg[]>(`/warehouses?${qs}`);
};

export const getWarehouseTimeseries = (params: {
  days?: number;
  warehouse?: string;
}): Promise<WarehouseMetric[]> => {
  const qs = new URLSearchParams();
  if (params.days) qs.set('days', String(params.days));
  if (params.warehouse) qs.set('warehouse', params.warehouse);
  return request<WarehouseMetric[]>(`/warehouses/timeseries?${qs}`);
};

export const getAnomalies = (params: { days?: number } = {}): Promise<AnomalyResponse[]> => {
  const qs = new URLSearchParams();
  if (params.days) qs.set('days', String(params.days));
  return request<AnomalyResponse[]>(`/anomalies?${qs}`);
};

export const getReports = (): Promise<ReportResponse[]> =>
  request<ReportResponse[]>('/reports');

export const generateReport = (): Promise<ReportResponse> =>
  request<ReportResponse>('/reports/generate', { method: 'POST' });

export const getReport = (id: number): Promise<ReportResponse> =>
  request<ReportResponse>(`/reports/${id}`);

export const getSettings = (): Promise<SettingsResponse> =>
  request<SettingsResponse>('/settings');

export const updateSettings = (data: Partial<SettingsResponse>): Promise<SettingsResponse> =>
  request<SettingsResponse>('/settings', {
    method: 'PUT',
    body: JSON.stringify(data),
  });

export const triggerSync = (): Promise<{ status: string }> =>
  request<{ status: string }>('/sync', { method: 'POST' });

export const getSyncStatus = (): Promise<SyncStatus> =>
  request<SyncStatus>('/sync/status');

export const getSchedulerJobs = (): Promise<SchedulerJob[]> =>
  request<SchedulerJob[]>('/scheduler/jobs');

export const triggerScheduler = (): Promise<{ status: string }> =>
  request<{ status: string }>('/scheduler/trigger', { method: 'POST' });

export const testSnowflakeConnection = (): Promise<{ status: string; message: string }> =>
  request<{ status: string; message: string }>('/settings/test-snowflake', { method: 'POST' });

export const testEmailConnection = (): Promise<{ status: string; message: string }> =>
  request<{ status: string; message: string }>('/settings/test-email', { method: 'POST' });

export const getDbtBreakdown = (params: { days?: number } = {}): Promise<DbtModelAgg[]> => {
  const qs = new URLSearchParams();
  if (params.days) qs.set('days', String(params.days));
  return request<DbtModelAgg[]>(`/dbt?${qs}`);
};

// ─── Savings Advisor ─────────────────────────────────────────────────────────

export interface AdvisorFinding {
  check_id: string;
  title: string;
  category: 'compute' | 'storage' | 'cloud_services' | 'governance' | 'performance';
  severity: 'high' | 'medium' | 'low' | 'info';
  object_name: string;
  monthly_savings_usd: number;
  monthly_cost_usd: number;
  evidence: string;
  recommendation: string;
  fix_sql: string;
  docs_url: string;
}

export interface AdvisorResult {
  generated_at: string | null;
  account?: string;
  days?: number;
  credit_price_usd?: number;
  monthly_compute_spend_usd?: number;
  monthly_savings_usd: number;
  annual_savings_usd?: number;
  findings: AdvisorFinding[];
  skipped?: Record<string, string>;
  demo?: boolean;
  executive_summary?: string;
  changes?: AdvisorChanges;
}

export interface AdvisorChanges {
  previous_generated_at: string | null;
  resolved: { title: string; object_name: string; monthly_savings_usd: number }[];
  new_count: number;
  savings_captured_usd: number;
}

export interface AdvisorHistoryPoint {
  generated_at: string;
  monthly_savings_usd: number;
}

export const getAdvisorHistory = (): Promise<AdvisorHistoryPoint[]> =>
  request<AdvisorHistoryPoint[]>('/advisor/history');

export const getAdvisor = (): Promise<AdvisorResult> => request<AdvisorResult>('/advisor');

export const runAdvisor = (days = 30): Promise<AdvisorResult> =>
  request<AdvisorResult>(`/advisor/run?days=${days}`, { method: 'POST' });

export const explainAdvisor = (): Promise<{ executive_summary: string }> =>
  request<{ executive_summary: string }>('/advisor/explain', { method: 'POST' });

// ─── Accounts ─────────────────────────────────────────────────────────────────

export interface AccountSummary {
  name: string;
  label: string;
  snowflake_account: string;
  connected: boolean;
  last_sync_status: string | null;
  last_synced: string | null;
  total_credits_7d: number;
  total_cost_7d: number;
  total_credits_30d: number;
  total_cost_30d: number;
  open_anomalies: number;
  monthly_savings_usd: number | null;
  error: string | null;
}

export interface AccountsOverview {
  accounts: AccountSummary[];
  default_account: string;
  total_credits_7d: number;
  total_cost_7d: number;
  total_credits_30d: number;
  total_cost_30d: number;
  open_anomalies: number;
  monthly_savings_usd: number;
}

export const getAccounts = (): Promise<AccountsOverview> =>
  request<AccountsOverview>('/accounts');

export const syncAllAccounts = (): Promise<{ status: string; accounts: string[] }> =>
  request<{ status: string; accounts: string[] }>('/accounts/sync', { method: 'POST' });

// ─── Users (per-user cost attribution) ───────────────────────────────────────

export type AttributionMethod = 'attributed' | 'estimated' | 'mixed' | 'none';

export interface UserCost {
  user_name: string;
  credits: number;
  compute_credits: number;
  cloud_services_credits: number;
  cost_usd: number;
  pct_of_total: number;
  query_count: number;
  execution_hours: number;
  top_warehouse: string | null;
  previous_credits: number | null;
  change_pct: number | null;
  daily_budget: number | null;
  period_budget: number | null;
  pct_of_budget: number | null;
  over_budget: boolean;
}

export interface UserCostSummary {
  days: number;
  start_date: string;
  end_date: string;
  method: AttributionMethod;
  total_credits: number;
  total_cost_usd: number;
  idle_credits: number;
  idle_cost_usd: number;
  user_count: number;
  has_previous_period: boolean;
  users: UserCost[];
  series_users: string[];
  daily: { date: string; credits: Record<string, number> }[];
}

export interface UserDetail {
  user_name: string;
  days: number;
  method: AttributionMethod;
  credits: number;
  cost_usd: number;
  query_count: number;
  by_warehouse: {
    warehouse_name: string;
    credits: number;
    cost_usd: number;
    query_count: number;
    pct_of_user: number;
  }[];
  daily: {
    date: string;
    compute_credits: number;
    cloud_services_credits: number;
    query_count: number;
  }[];
}

export const getUserCosts = (days = 30): Promise<UserCostSummary> =>
  request<UserCostSummary>(`/users?days=${days}`);

export const getUserDetail = (name: string, days = 30): Promise<UserDetail> =>
  request<UserDetail>(`/users/detail?${new URLSearchParams({ name, days: String(days) })}`);

export interface TeamMember {
  user_name: string;
  credits: number;
  cost_usd: number;
  pct_of_team: number;
}

export interface TeamCost {
  name: string;
  configured: boolean;
  credits: number;
  compute_credits: number;
  cloud_services_credits: number;
  cost_usd: number;
  pct_of_total: number;
  query_count: number;
  previous_credits: number | null;
  change_pct: number | null;
  daily_budget: number | null;
  period_budget: number | null;
  pct_of_budget: number | null;
  over_budget: boolean;
  member_count: number;
  members: TeamMember[];
}

export interface TeamCostSummary {
  days: number;
  start_date: string;
  end_date: string;
  configured: boolean;
  method: AttributionMethod;
  total_credits: number;
  total_cost_usd: number;
  unassigned_credits: number;
  unassigned_cost_usd: number;
  idle_credits: number;
  idle_cost_usd: number;
  has_previous_period: boolean;
  teams: TeamCost[];
  series_teams: string[];
  daily: { date: string; credits: Record<string, number> }[];
}

export const getTeamCosts = (days = 30): Promise<TeamCostSummary> =>
  request<TeamCostSummary>(`/teams?days=${days}`);

export interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  read_only: boolean;
}

export const getAuthStatus = (): Promise<AuthStatus> => request<AuthStatus>('/auth/status');

export const signIn = (token: string): Promise<AuthStatus> =>
  request<AuthStatus>('/auth/login', { method: 'POST', body: JSON.stringify({ token }) });

export const signOut = (): Promise<AuthStatus> =>
  request<AuthStatus>('/auth/logout', { method: 'POST' });
