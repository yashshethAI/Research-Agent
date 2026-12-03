export type UserRole =
  | 'Professional'
  | 'Intern / Article Assistant'
  | 'Partner / Counsel';

export interface EvidenceRecord {
  source_id?: string;
  title?: string;
  url?: string;
  authority?: string;
  section_or_rule?: string;
  excerpt?: string;
  sha256_hash?: string;
  source_tier?: 'official' | 'verified_secondary' | 'unverified_fallback' | string;
  fetch_status?: string;
  verified?: boolean;
}

export interface StageTiming {
  node: string;
  duration_ms: number;
  tier?: string;
  status?: string;
}

export interface MessageMetadata {
  research_id?: string;
  evidence_count?: number;
  evidence?: EvidenceRecord[];
  needs_clarification?: boolean;
  confidence_score?: number | null;
  verification_status?: string | null;
  user_role?: string;
  duration_ms?: number | null;
  stage_timings?: StageTiming[];
  stream_mode?: 'streaming' | 'standard';
  search_tiers_used?: string[];
  node_errors?: Array<Record<string, unknown>>;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp?: string;
  metadata: MessageMetadata;
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailResponse {
  conversation_id: string;
  messages: Array<{
    message_id?: string;
    conversation_id?: string;
    role: 'user' | 'assistant';
    content: string;
    timestamp?: string;
    metadata?: MessageMetadata;
  }>;
}

export interface ChatRequest {
  query: string;
  conversation_id: string;
  user_role: UserRole;
  stream: boolean;
}

export interface ChatResponse {
  research_id: string;
  conversation_id: string;
  answer: string;
  evidence: EvidenceRecord[];
  citations: Array<Record<string, unknown>>;
  needs_clarification: boolean;
  clarification_prompt?: string | null;
  llm_configured: boolean;
  search_tiers_used: string[];
  node_errors: Array<Record<string, unknown>>;
  confidence_score?: number | null;
  verification_status?: string | null;
  status: string;
}

export interface HealthResponse {
  status: string;
  app_name?: string;
  environment?: string;
  timestamp?: string;
  llm_status?: {
    configured: boolean;
    reachable: boolean;
    model?: string;
    message?: string;
  };
  research_llm_status?: {
    configured: boolean;
    reachable: boolean;
    model?: string;
    message?: string;
  };
  search_status?: {
    configured: boolean;
    reachable: boolean;
    provider?: string;
    base_url?: string | null;
    allow_unverified_fallback?: boolean;
    site_operators_official_only?: boolean;
    message?: string;
  };
}

export interface ConfigStatusResponse {
  app_name: string;
  app_env: string;
  llm_configured: boolean;
  llm_base_url?: string | null;
  llm_model?: string | null;
  research_llm_base_url?: string | null;
  research_llm_model?: string | null;
  search_configured: boolean;
  search_provider: string;
  search_reachable: boolean;
  search_base_url?: string | null;
  search_fallback_engines?: string | null;
  search_cache_ttl_seconds: number;
  source_cache_ttl_seconds: number;
  search_status_message?: string | null;
  official_domains_count: number;
  verified_secondary_domains_count: number;
  allow_unverified_fallback: boolean;
  search_use_site_operators: boolean;
  search_site_operators_official_only: boolean;
  data_dir_writable: boolean;
}

export interface ResearchSessionResponse {
  research_id: string;
  evidence?: EvidenceRecord[];
  metadata?: {
    execution_trace?: Array<{
      node: string;
      tier?: string;
      status?: string;
      duration_ms?: number;
    }>;
    confidence_score?: number | null;
    verification_status?: string | null;
    citation_validation?: {
      confidence_score?: number | null;
    };
    verification_result?: {
      status?: string | null;
    };
  };
}

export type SSEEvent =
  | { event: 'started'; conversation_id: string; research_id: string }
  | { event: 'heartbeat'; elapsed_s: number }
  | {
      event: 'step';
      node: string;
      tier?: string | null;
      label: string;
      status: string;
    }
  | {
      event: 'complete';
      conversation_id: string;
      research_id: string;
      answer: string;
      evidence: EvidenceRecord[];
      citations: Array<Record<string, unknown>>;
      needs_clarification: boolean;
      search_tiers_used: string[];
      node_errors: Array<Record<string, unknown>>;
      confidence_score?: number | null;
      verification_status?: string | null;
    }
  | { event: 'error'; research_id?: string; detail: string };

export interface PipelineStepItem {
  key: string;
  node: string;
  stageNumber: number;
  label: string;
  tier?: string | null;
  completedAtMs: number;
}
