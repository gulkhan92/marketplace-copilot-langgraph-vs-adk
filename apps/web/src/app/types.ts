/** Response shapes of the analytics API (see docs/API.md and the OpenAPI document). */
import type { MetricFormat } from "./format";

export type Period = { date_from: string; date_to: string };
export type MetricInfo = { name: string; label: string; format: MetricFormat; description: string; tooltip: string; assumption: boolean };
export type Comparison = { value: number | null; delta: number | null; delta_pct: number | null; period: Period };
export type SparkPoint = { period: string; value: number | null };
export type Kpi = {
  metric: MetricInfo;
  available: boolean;
  reason: string | null;
  value: number | null;
  previous_period: Comparison | null;
  previous_year: Comparison | null;
  sparkline: SparkPoint[];
};
export type KpiResponse = { period: Period; grain: string; kpis: Kpi[] };
export type SeriesPoint = { period: string; value: number | null; moving_average: number | null; comparison: number | null };
export type TimeseriesResponse = {
  metric: MetricInfo;
  grain: string;
  period: Period;
  compare: string;
  moving_average_window: number;
  total: number | null;
  comparison_total: number | null;
  points: SeriesPoint[];
};
export type BreakdownRow = { key: string; label: string | null; value: number | null; share: number | null; orders: number | null; extra: Record<string, number | null> };
export type BreakdownResponse = { metric: MetricInfo; dimension: string; period: Period; total: number | null; rows: BreakdownRow[] };
export type FunnelResponse = {
  period: Period;
  total_orders: number;
  stages: { stage: string; orders: number; share: number | null }[];
  by_status: Record<string, number>;
  cancellation_rate: number | null;
  note: string;
};
export type HeatmapResponse = { metric: string; period: Period; weekdays: string[]; hours: number[]; matrix: number[][]; max: number };
export type CohortResponse = { months: number; cohorts: { cohort: string; size: number; retention: (number | null)[] }[]; note: string };
export type NewRepeatResponse = {
  grain: string;
  period: Period;
  points: { period: string; new_customers: number | null; repeat_customers: number | null; unique_customers: number | null; repeat_rate: number | null }[];
};
export type DeliverySummary = { period: Period; metrics: Kpi[] };
export type DeliveryDistribution = {
  period: Period;
  bin_days: number;
  orders: number;
  mean: number | null;
  p50: number | null;
  p90: number | null;
  p95: number | null;
  bins: { lower: number; upper: number | null; orders: number }[];
};
export type DeliveryInsights = {
  period: Period;
  orders: number;
  mean_gap_days: number | null;
  median_gap_days: number | null;
  gap_bins: { lower: number; upper: number | null; orders: number }[];
  review_impact: { key: string; label: string; orders: number; reviewed_orders: number; avg_review_score: number | null; low_score_share: number | null }[];
  state_spread: { state: string; label: string | null; orders: number; p05: number | null; q1: number | null; median: number | null; q3: number | null; p95: number | null }[];
  note: string;
};
export type SellerRow = { seller_id: string; gmv: number | null; orders: number | null; on_time_rate: number | null; avg_review_score: number | null; share: number | null; trend: (number | null)[] };
export type TopSellersResponse = { period: Period; total_gmv: number | null; sellers: SellerRow[] };
export type ParetoResponse = {
  sellers: number;
  top_10pct_share: number | null;
  total_revenue: number | null;
  points: { seller_rank: number; seller_rank_pct: number; cumulative_share: number; revenue: number }[];
  note: string;
};
export type ForecastResponse = {
  metric: MetricInfo;
  grain: string;
  model: string;
  seasonal_periods: number | null;
  history: SparkPoint[];
  forecast: { period: string; value: number; lower_80: number; upper_80: number; lower_95: number; upper_95: number }[];
  history_months: number;
  note: string;
};
export type ReviewHit = {
  id: number;
  text: string;
  highlight: string | null;
  score: number;
  language: string;
  state: string | null;
  category: string | null;
  seller_id: string | null;
  created_at: string | null;
  sentiment: string | null;
  topic: string | null;
  relevance: number;
};
export type ReviewSearchResponse = {
  query: string;
  mode_requested: string;
  mode_used: string;
  degraded_reason: string | null;
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
  results: ReviewHit[];
};
export type TopicRow = { topic_id: number; label: string | null; keywords: string[]; reviews: number; share: number; avg_score: number | null; negative_share: number | null };
export type TopicsResponse = { total_reviews: number; topics: TopicRow[] };
export type SentimentPoint = { period: string; reviews: number | null; avg_score: number | null; positive_share: number | null; negative_share: number | null };
export type SentimentTrendResponse = { grain: string; period: Period; points: SentimentPoint[] };
export type Translation = { review_id: number; source_language: string; target_language: string; text: string; machine_translated: boolean; model: string };
export type FilterOptions = {
  states: { code: string; name: string; region: string }[];
  categories: { name: string; items: number }[];
  sellers: string[];
  payment_types: string[];
  order_statuses: string[];
  date_bounds: Period | null;
  default_range: Period | null;
  grains: string[];
  compare_modes: string[];
  metrics: MetricInfo[];
  commission_rate_default: number;
};
export type SavedView = { view_id: string; name: string; page: string; filters: Record<string, string | string[]>; created_at: string };
export type OrdersPerCustomerBin = { orders: number; open_ended: boolean; customers: number; share: number | null };
export type OrdersPerCustomerResponse = {
  period: Period;
  customers: number;
  repeat_customers: number;
  repeat_share: number | null;
  bins: OrdersPerCustomerBin[];
  note: string;
};
export type ScoreDistribution = { total: number; average: number | null; counts: number[] };
