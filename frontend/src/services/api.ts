import type {
  ChatRequest,
  ChatResponse,
  ConfigStatusResponse,
  ConversationDetailResponse,
  ConversationSummary,
  HealthResponse,
  KnowledgeCoverageResponse,
  KnowledgeStatusResponse,
  ProvisionHubResponse,
  ResearchSessionResponse,
  SSEEvent,
} from '../types/api';

const API_BASE = '/api/v1';

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    const text = await resp.text().catch(() => '');
    throw new Error(text || `HTTP ${resp.status} ${resp.statusText}`);
  }
  return (await resp.json()) as T;
}

export const apiClient = {
  async getHealth(): Promise<HealthResponse> {
    try {
      return await fetchJson<HealthResponse>(`${API_BASE}/health`);
    } catch {
      return { status: 'unreachable' };
    }
  },

  async getConfigStatus(): Promise<ConfigStatusResponse> {
    try {
      return await fetchJson<ConfigStatusResponse>(`${API_BASE}/config/status`);
    } catch {
      return {
        app_name: 'GST Practice Copilot',
        app_env: 'development',
        llm_configured: false,
        search_configured: false,
        search_provider: 'searxng',
        search_reachable: false,
        search_cache_ttl_seconds: 3600,
        source_cache_ttl_seconds: 21600,
        official_domains_count: 0,
        verified_secondary_domains_count: 0,
        allow_unverified_fallback: false,
        search_use_site_operators: false,
        data_dir_writable: false,
      };
    }
  },

  async listConversations(): Promise<ConversationSummary[]> {
    try {
      return await fetchJson<ConversationSummary[]>(`${API_BASE}/conversations`);
    } catch {
      return [];
    }
  },

  async getConversation(conversationId: string): Promise<ConversationDetailResponse['messages']> {
    try {
      const data = await fetchJson<ConversationDetailResponse>(
        `${API_BASE}/conversations/${encodeURIComponent(conversationId)}`,
      );
      return data.messages ?? [];
    } catch {
      return [];
    }
  },

  async deleteConversation(conversationId: string): Promise<boolean> {
    try {
      await fetchJson(`${API_BASE}/conversations/${encodeURIComponent(conversationId)}`, {
        method: 'DELETE',
      });
      return true;
    } catch {
      return false;
    }
  },

  async getResearchSession(researchId: string): Promise<ResearchSessionResponse | null> {
    try {
      return await fetchJson<ResearchSessionResponse>(
        `${API_BASE}/research/${encodeURIComponent(researchId)}`,
      );
    } catch {
      return null;
    }
  },

  async getKnowledgeStatus(): Promise<KnowledgeStatusResponse | null> {
    try {
      return await fetchJson<KnowledgeStatusResponse>(`${API_BASE}/knowledge/status`);
    } catch {
      return null;
    }
  },

  async getProvisionHub(sectionId: string): Promise<ProvisionHubResponse> {
    return await fetchJson<ProvisionHubResponse>(
      `${API_BASE}/knowledge/provision/${encodeURIComponent(sectionId)}`,
    );
  },

  async getKnowledgeCoverage(): Promise<KnowledgeCoverageResponse | null> {
    try {
      return await fetchJson<KnowledgeCoverageResponse>(`${API_BASE}/knowledge/coverage`);
    } catch {
      return null;
    }
  },

  async sendChat(payload: ChatRequest, signal?: AbortSignal): Promise<ChatResponse> {
    return await fetchJson<ChatResponse>(`${API_BASE}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, stream: false }),
      signal,
    });
  },

  async streamChat(
    payload: ChatRequest,
    onEvent: (event: SSEEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const resp = await fetch(`${API_BASE}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, stream: true }),
      signal,
    });

    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      throw new Error(`Backend streaming error (${resp.status}): ${text}`);
    }

    if (!resp.body) {
      throw new Error('Streaming response body is unavailable.');
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const rawJson = line.slice(6).trim();
          if (rawJson) {
            try {
              const parsed = JSON.parse(rawJson) as SSEEvent;
              onEvent(parsed);
            } catch {
              // Ignore malformed partial SSE frame
            }
          }
        }
      }
    }

    if (buffer.startsWith('data: ')) {
      const rawJson = buffer.slice(6).trim();
      if (rawJson) {
        try {
          onEvent(JSON.parse(rawJson) as SSEEvent);
        } catch {
          // Ignore trailing malformed frame
        }
      }
    }
  },
};
