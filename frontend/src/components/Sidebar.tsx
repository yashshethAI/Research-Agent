import { useState } from 'react';
import {
  CheckCircle2,
  Database,
  MessageSquarePlus,
  Search,
  Server,
  Trash2,
  AlertTriangle,
} from 'lucide-react';
import type {
  ConfigStatusResponse,
  ConversationSummary,
  KnowledgeStatusResponse,
} from '../types/api';

interface SidebarProps {
  configStatus: ConfigStatusResponse | null;
  knowledgeStatus: KnowledgeStatusResponse | null;
  conversations: ConversationSummary[];
  currentConversationId: string;
  onNewChat: () => void;
  onSelectConversation: (conversationId: string) => void;
  onDeleteConversation: (conversationId: string) => void;
}

export function Sidebar({
  configStatus,
  knowledgeStatus,
  conversations,
  currentConversationId,
  onNewChat,
  onSelectConversation,
  onDeleteConversation,
}: SidebarProps) {
  const [showConnectionDetails, setShowConnectionDetails] = useState(false);

  const llmConfigured = configStatus?.llm_configured ?? false;
  const searchConfigured = configStatus?.search_configured ?? false;
  const searchReachable = configStatus?.search_reachable ?? false;
  const searchProvider = (configStatus?.search_provider || 'searxng').toUpperCase();

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <div className="brand-row">
          <span className="brand-icon" aria-hidden="true">⚖️</span>
          <div>
            <h1 className="brand-title">GST Practice Copilot</h1>
            <p className="brand-subtitle">AI Legal Research Agent · India</p>
          </div>
        </div>

        <button
          type="button"
          className="btn-primary new-chat-btn"
          onClick={onNewChat}
        >
          <MessageSquarePlus size={16} />
          <span>New Legal Query</span>
        </button>
      </div>

      <section className="sidebar-section">
        <div className="section-label-row">
          <span className="section-label">Engine Status</span>
          <button
            type="button"
            className="text-toggle-btn"
            onClick={() => setShowConnectionDetails((prev) => !prev)}
          >
            {showConnectionDetails ? 'Hide details' : 'Details'}
          </button>
        </div>

        <div className="status-stack">
          <div className={`status-pill ${llmConfigured ? 'ok' : 'warn'}`}>
            {llmConfigured ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            <div className="status-pill-text">
              <span className="status-title">
                {llmConfigured
                  ? `Answer LLM: ${configStatus?.llm_model || 'Configured'}`
                  : 'LLM: Not Configured'}
              </span>
              {llmConfigured && configStatus?.research_llm_model && (
                <span className="status-sub">
                  Planner: {configStatus.research_llm_model}
                </span>
              )}
            </div>
          </div>

          <div
            className={`status-pill ${
              !searchConfigured ? 'neutral' : searchReachable ? 'ok' : 'warn'
            }`}
          >
            {searchReachable ? <Search size={14} /> : <AlertTriangle size={14} />}
            <div className="status-pill-text">
              <span className="status-title">
                {!searchConfigured
                  ? `Search: ${searchProvider} URL Required`
                  : searchReachable
                    ? `Search: ${searchProvider} Ready`
                    : `Search: ${searchProvider} Unreachable`}
              </span>
              {!searchReachable && configStatus?.search_status_message && (
                <span className="status-sub">{configStatus.search_status_message}</span>
              )}
            </div>
          </div>

          <div
            className={`status-pill ${
              !knowledgeStatus?.enabled ? 'neutral' : knowledgeStatus.reachable ? 'ok' : 'warn'
            }`}
          >
            {knowledgeStatus?.reachable ? <Database size={14} /> : <AlertTriangle size={14} />}
            <div className="status-pill-text">
              <span className="status-title">
                {!knowledgeStatus
                  ? 'Knowledge DB: Checking...'
                  : !knowledgeStatus.enabled
                    ? 'Knowledge DB: Disabled'
                    : knowledgeStatus.reachable
                      ? `Knowledge DB: ${knowledgeStatus.documents} docs`
                      : 'Knowledge DB: Offline'}
              </span>
              {knowledgeStatus?.reachable && (
                <span className="status-sub">
                  {knowledgeStatus.chunks} chunks ·{' '}
                  {knowledgeStatus.embedding_configured
                    ? `${knowledgeStatus.embedded_chunks} embedded`
                    : 'Lexical FTS mode'}
                </span>
              )}
            </div>
          </div>
        </div>

        {showConnectionDetails && configStatus && (
          <div className="connection-details-card">
            <div className="detail-row">
              <span><Server size={12} /> Answer URL</span>
              <code>{configStatus.llm_base_url || 'Not Set'}</code>
            </div>
            <div className="detail-row">
              <span>Planner URL</span>
              <code>{configStatus.research_llm_base_url || 'Same as Answer'}</code>
            </div>
            <div className="detail-row">
              <span>Search URL</span>
              <code>{configStatus.search_base_url || 'Not Set'}</code>
            </div>
            <div className="detail-row">
              <span>Fallbacks</span>
              <code>{configStatus.search_fallback_engines || 'None'}</code>
            </div>
            <div className="detail-row">
              <span>Cache TTLs</span>
              <code>
                {configStatus.search_cache_ttl_seconds}s / {configStatus.source_cache_ttl_seconds}s
              </code>
            </div>
            <div className="detail-row">
              <span>Domains (T1 / T2)</span>
              <code>
                {configStatus.official_domains_count} / {configStatus.verified_secondary_domains_count}
              </code>
            </div>
            <div className="detail-row">
              <span><Database size={12} /> Open-Web Fallback</span>
              <code>{configStatus.allow_unverified_fallback ? 'Enabled' : 'Disabled'}</code>
            </div>
          </div>
        )}
      </section>

      <section className="sidebar-section sessions-section">
        <div className="section-label-row">
          <span className="section-label">Research Sessions</span>
          <span className="session-count">{conversations.length}</span>
        </div>

        {conversations.length === 0 ? (
          <p className="empty-sessions">No previous research sessions found.</p>
        ) : (
          <ul className="session-list">
            {conversations.map((conv) => {
              const isActive = conv.conversation_id === currentConversationId;
              return (
                <li
                  key={conv.conversation_id}
                  className={`session-item ${isActive ? 'active' : ''}`}
                >
                  <button
                    type="button"
                    className="session-select-btn"
                    onClick={() => onSelectConversation(conv.conversation_id)}
                    title={conv.title}
                  >
                    <span className="session-title">{conv.title}</span>
                    <span className="session-meta">{conv.message_count} msgs</span>
                  </button>
                  <button
                    type="button"
                    className="session-delete-btn"
                    onClick={() => onDeleteConversation(conv.conversation_id)}
                    title="Delete this session"
                    aria-label={`Delete session ${conv.title}`}
                  >
                    <Trash2 size={14} />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </aside>
  );
}
