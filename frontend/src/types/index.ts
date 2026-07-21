/**
 * Type definitions for the application
 */

// User types
export interface User {
  id: number;
  email: string;
  username: string;
  full_name: string | null;
  is_active: boolean;
  created_at: string;
}

export interface LoginCredentials {
  email: string;
  password: string;
}

export interface RegisterData {
  email: string;
  username: string;
  password: string;
  full_name?: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
}

// Report types
export interface Report {
  id: number;
  company_name: string;
  report_year: number | null;
  filename: string;
  status: 'uploaded' | 'queued' | 'processing' | 'completed' | 'failed';
  created_at: string;
}

export type ProcessingJobStatus = 'queued' | 'processing' | 'completed' | 'failed';

export interface ProcessingJob {
  id: string;
  report_id: number;
  status: ProcessingJobStatus;
  stage: string;
  progress: number;
  attempts: number;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ReportUploadResponse {
  message: string;
  report_id: number;
  job_id: string;
  company_name: string;
  artifacts: Record<string, string>;
  status: 'queued';
}

export interface FinancialData {
  company_name: string;
  report_year: number;
  revenue: {
    current_year: number | null;
    previous_year: number | null;
    currency: string;
  };
  net_income: {
    current_year: number | null;
    previous_year: number | null;
  };
  total_assets: number | null;
  total_liabilities: number | null;
  shareholders_equity: number | null;
  cash_flow: {
    operating: number | null;
    investing: number | null;
    financing: number | null;
  };
  key_metrics: {
    eps: number | null;
    pe_ratio: number | null;
    roe: number | null;
    debt_to_equity: number | null;
  };
  segment_revenue: Array<{ segment: string; revenue: number }>;
  geographic_revenue: Array<{ region: string; revenue: number }>;
}

// Prediction types
export interface Predictions {
  success?: boolean;
  error?: string;
  report_id?: number;
  timestamp?: string;
  analysis_mode: 'scenario_projection' | 'forecast';
  data_points: number;
  data_frequency: 'annual' | 'quarterly';
  sufficient_for_forecast: boolean;
  scenarios: ForecastScenario[];
  assumptions: string[];
  warnings: string[];
  observed_periods?: ForecastValue[];
  validation?: ForecastValidation[];
  selected_model?: 'naive' | 'drift' | 'exponential_smoothing';
  forecast?: Array<ForecastValue & {
    growth_rate: number | null;
    currency?: string;
  }>;
}

export interface ForecastValue {
  period: string | number;
  value: number;
}

export interface ForecastScenario {
  name: 'downside' | 'base' | 'upside';
  description: string;
  growth_rate: number;
  projections: ForecastValue[];
}

export interface ForecastValidation {
  model: 'naive' | 'drift' | 'exponential_smoothing';
  mae: number;
  mape: number | null;
  walk_forward_folds: number;
}

// Chat types
export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface AgenticAnalysisResult {
  success: boolean;
  query: string;
  tool_call?: {
    name: 'calculate_ratio' | 'compare_periods' | 'detect_outliers' | 'rank_segments' | 'create_chart' | 'summarize_trends';
    arguments: Record<string, unknown>;
  } | null;
  result?: Record<string, unknown> | null;
  explanation?: string;
  error?: string;
  attempts?: number;
}

// Visualization types
export interface Visualization {
  path: string;
  type: string;
}

// Lead Analysis types
export interface LeadAnalysis {
  investment_score: number;
  key_strengths: string[];
  risk_factors: string[];
  action_items: string[];
  recommendation: string;
}
