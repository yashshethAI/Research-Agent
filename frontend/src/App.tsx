import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, BarChart3, BookOpen, Menu, MessageSquare, X } from 'lucide-react';
import { ChatMessage } from './components/ChatMessage';
import { Composer } from './components/Composer';
import { CoveragePanel } from './components/CoveragePanel';
import { ProvisionHubPanel } from './components/ProvisionHubPanel';
import { Sidebar } from './components/Sidebar';
import { useChatController } from './hooks/useChatController';

type WorkspaceTab = 'chat' | 'provisions' | 'coverage';

const EXAMPLE_QUERIES = [
  'What is the legal position on availing ITC after the due date under Section 16(4) following Finance (No. 2) Act, 2024?',
  'Is GST applicable on remuneration paid to executive directors under reverse charge mechanism (RCM)?',
  'Determine the place of supply for cross-border software support services where recipient is in Germany under Section 13 of IGST Act.',
  'Can departmental audit proceedings be initiated under Section 65 after issuance of SCN under Section 73?',
];

export function App() {
  const {
    conversationId,
    messages,
    conversations,
    configStatus,
    health,
    knowledgeStatus,
    streamingEnabled,
    toggleStreaming,
    isGenerating,
    liveElapsedMs,
    activeStageLabel,
    completedSteps,
    activeStreamMode,
    handleNewChat,
    handleSelectConversation,
    handleDeleteConversation,
    sendMessage,
    handleStop,
  } = useChatController();

  const [input, setInput] = useState('');
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('chat');
  const [selectedProvision, setSelectedProvision] = useState('Section 16');
  const bottomAnchorRef = useRef<HTMLDivElement | null>(null);

  const handleInspectProvision = (provision: string) => {
    setSelectedProvision(provision);
    setActiveTab('provisions');
  };

  useEffect(() => {
    bottomAnchorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, completedSteps.length]);

  const handleSubmit = () => {
    if (!input.trim() || isGenerating) return;
    const text = input;
    setInput('');
    void sendMessage(text);
  };

  const backendOffline = health?.status === 'unreachable';
  const searchStatus = health?.search_status;
  const searchOffline =
    !backendOffline &&
    Boolean(searchStatus?.configured) &&
    searchStatus?.reachable === false;

  return (
    <div className="app-shell">
      <div className={`sidebar-drawer ${mobileSidebarOpen ? 'open' : ''}`}>
        <Sidebar
          configStatus={configStatus}
          knowledgeStatus={knowledgeStatus}
          conversations={conversations}
          currentConversationId={conversationId}
          onNewChat={() => {
            handleNewChat();
            setActiveTab('chat');
            setMobileSidebarOpen(false);
          }}
          onSelectConversation={(cid) => {
            void handleSelectConversation(cid);
            setActiveTab('chat');
            setMobileSidebarOpen(false);
          }}
          onDeleteConversation={(cid) => {
            void handleDeleteConversation(cid);
          }}
        />
      </div>

      {mobileSidebarOpen && (
        <div
          className="sidebar-backdrop"
          onClick={() => setMobileSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <main className="main-workspace">
        <header className="workspace-header">
          <div className="header-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setMobileSidebarOpen((v) => !v)}
              aria-label="Toggle sidebar"
            >
              {mobileSidebarOpen ? <X size={18} /> : <Menu size={18} />}
            </button>
            <div>
              <h2 className="workspace-title">⚖️ GST Practice Copilot — India</h2>
              <p className="workspace-subtitle">
                Autonomous Legal Research &amp; Advisory Engine for Indian Chartered Accountants and Tax Advocates
              </p>
            </div>
          </div>

          <nav className="workspace-tabs" aria-label="Workspace views">
            <button
              type="button"
              className={`workspace-tab-btn ${activeTab === 'chat' ? 'active' : ''}`}
              onClick={() => setActiveTab('chat')}
            >
              <MessageSquare size={14} />
              <span>Legal Research</span>
            </button>
            <button
              type="button"
              className={`workspace-tab-btn ${activeTab === 'provisions' ? 'active' : ''}`}
              onClick={() => setActiveTab('provisions')}
            >
              <BookOpen size={14} />
              <span>All-About Provisions</span>
            </button>
            <button
              type="button"
              className={`workspace-tab-btn ${activeTab === 'coverage' ? 'active' : ''}`}
              onClick={() => setActiveTab('coverage')}
            >
              <BarChart3 size={14} />
              <span>Corpus &amp; Coverage</span>
            </button>
          </nav>
        </header>

        {backendOffline && (
          <div className="banner banner-error" role="alert">
            <AlertTriangle size={16} />
            <div>
              <strong>FastAPI Backend Offline:</strong> Unable to connect to{' '}
              <code>http://127.0.0.1:8000</code>. Start it via{' '}
              <code>uvicorn backend.app.main:app --host 127.0.0.1 --port 8000</code>.
            </div>
          </div>
        )}

        {searchOffline && (
          <div className="banner banner-warn" role="status">
            <AlertTriangle size={16} />
            <div>
              <strong>
                Search Service Unreachable ({(searchStatus?.provider || 'searxng').toUpperCase()}):
              </strong>{' '}
              {searchStatus?.message || 'Cannot connect to SearXNG.'} Ensure Docker Desktop and the{' '}
              <code>searxng</code> container are running before submitting queries.
            </div>
          </div>
        )}

        {activeTab === 'provisions' && <ProvisionHubPanel initialProvision={selectedProvision} />}

        {activeTab === 'coverage' && <CoveragePanel />}

        {activeTab === 'chat' && (
          <>
            <div className="chat-scroll-region">
              {messages.length === 0 ? (
                <div className="welcome-card">
                  <h3>Welcome to GST Practice Copilot</h3>
                  <p>
                    Ask any Indian GST statutory, ITC, RCM, place-of-supply, or compliance query to receive a concise bulleted legal advisory anchored to verified CBIC, GSTN, and judicial sources.
                  </p>
                  <div className="example-grid">
                    {EXAMPLE_QUERIES.map((q) => (
                      <button
                        key={q}
                        type="button"
                        className="example-chip"
                        onClick={() => setInput(q)}
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="messages-container">
                  {messages.map((msg, idx) => {
                    const isLastGenerating =
                      isGenerating && idx === messages.length - 1 && msg.role === 'assistant';
                    return (
                      <ChatMessage
                        key={msg.id}
                        message={msg}
                        isGenerating={isLastGenerating}
                        liveElapsedMs={isLastGenerating ? liveElapsedMs : 0}
                        activeStageLabel={isLastGenerating ? activeStageLabel : undefined}
                        completedSteps={isLastGenerating ? completedSteps : []}
                        streamMode={activeStreamMode}
                        onInspectProvision={handleInspectProvision}
                      />
                    );
                  })}
                  <div ref={bottomAnchorRef} />
                </div>
              )}
            </div>

            <Composer
              value={input}
              onChange={setInput}
              onSubmit={handleSubmit}
              onStop={handleStop}
              isGenerating={isGenerating}
              streamingEnabled={streamingEnabled}
              onToggleStreaming={toggleStreaming}
            />
          </>
        )}
      </main>
    </div>
  );
}

export default App;
