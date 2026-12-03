import { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient } from '../services/api';
import type {
  ChatMessage,
  ConfigStatusResponse,
  ConversationSummary,
  HealthResponse,
  KnowledgeStatusResponse,
  PipelineStepItem,
  StageTiming,
} from '../types/api';
import {
  getSavedTimingForResearch,
  saveTimingForResearch,
  sumExecutionTraceDurationMs,
} from '../utils/timing';

const STREAM_PREF_KEY = 'gst_copilot_streaming_enabled';

const STAGE_ORDER: Record<string, number> = {
  understand_query: 1,
  retrieve_evidence: 2,
  synthesize_answer: 3,
  verify_answer: 4,
  validate_citations: 5,
  save_session: 6,
};

function createUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2, 10)}`;
}

export function useChatController() {
  const [conversationId, setConversationId] = useState<string>(() => createUuid());
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [configStatus, setConfigStatus] = useState<ConfigStatusResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [knowledgeStatus, setKnowledgeStatus] = useState<KnowledgeStatusResponse | null>(null);

  const [streamingEnabled, setStreamingEnabled] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem(STREAM_PREF_KEY);
      return saved === null ? true : saved === 'true';
    } catch {
      return true;
    }
  });
  const userRole = 'Professional' as const;

  const [isGenerating, setIsGenerating] = useState(false);
  const [liveElapsedMs, setLiveElapsedMs] = useState(0);
  const [activeStageLabel, setActiveStageLabel] = useState('');
  const [completedSteps, setCompletedSteps] = useState<PipelineStepItem[]>([]);
  const [activeStreamMode, setActiveStreamMode] = useState<'streaming' | 'standard'>('streaming');

  const abortControllerRef = useRef<AbortController | null>(null);
  const timerIntervalRef = useRef<number | null>(null);

  const refreshBackendData = useCallback(async () => {
    const [cfg, hlth, convs, kg] = await Promise.all([
      apiClient.getConfigStatus(),
      apiClient.getHealth(),
      apiClient.listConversations(),
      apiClient.getKnowledgeStatus(),
    ]);
    setConfigStatus(cfg);
    setHealth(hlth);
    setConversations(convs);
    setKnowledgeStatus(kg);
  }, []);

  useEffect(() => {
    void refreshBackendData();
  }, [refreshBackendData]);

  const stopTimer = useCallback(() => {
    if (timerIntervalRef.current !== null) {
      window.clearInterval(timerIntervalRef.current);
      timerIntervalRef.current = null;
    }
  }, []);

  useEffect(() => () => stopTimer(), [stopTimer]);

  const toggleStreaming = useCallback(() => {
    setStreamingEnabled((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(STREAM_PREF_KEY, String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  }, []);

  const handleNewChat = useCallback(() => {
    if (isGenerating) return;
    setConversationId(createUuid());
    setMessages([]);
    setCompletedSteps([]);
    setActiveStageLabel('');
    void refreshBackendData();
  }, [isGenerating, refreshBackendData]);

  const handleSelectConversation = useCallback(
    async (selectedId: string) => {
      if (isGenerating) return;
      setConversationId(selectedId);
      const rawMessages = await apiClient.getConversation(selectedId);

      const hydrated: ChatMessage[] = await Promise.all(
        rawMessages.map(async (raw, idx) => {
          const meta = { ...(raw.metadata ?? {}) };
          const researchId = meta.research_id;

          if (raw.role === 'assistant' && researchId) {
            const localTiming = getSavedTimingForResearch(researchId);
            if (localTiming) {
              meta.duration_ms = meta.duration_ms ?? localTiming.durationMs;
              meta.stage_timings = meta.stage_timings ?? localTiming.stageTimings;
              meta.stream_mode = meta.stream_mode ?? localTiming.streamMode;
            }

            const needsEvidence = !meta.evidence || meta.evidence.length === 0;
            const needsTiming = meta.duration_ms === undefined || meta.duration_ms === null;

            if (needsEvidence || needsTiming) {
              const session = await apiClient.getResearchSession(researchId);
              if (session) {
                if (needsEvidence && session.evidence) {
                  meta.evidence = session.evidence;
                }
                if (needsTiming && session.metadata?.execution_trace) {
                  const { totalMs, stageTimings } = sumExecutionTraceDurationMs(
                    session.metadata.execution_trace,
                  );
                  if (totalMs !== null) {
                    meta.duration_ms = totalMs;
                    meta.stage_timings = stageTimings;
                  }
                }
              }
            }
          }

          return {
            id: raw.message_id || `${selectedId}-${idx}`,
            role: raw.role,
            content: raw.content,
            timestamp: raw.timestamp,
            metadata: meta,
          };
        }),
      );

      setMessages(hydrated);
      void refreshBackendData();
    },
    [isGenerating, refreshBackendData],
  );

  const handleDeleteConversation = useCallback(
    async (targetId: string) => {
      if (isGenerating) return;
      await apiClient.deleteConversation(targetId);
      if (targetId === conversationId) {
        setConversationId(createUuid());
        setMessages([]);
      }
      void refreshBackendData();
    },
    [conversationId, isGenerating, refreshBackendData],
  );

  const handleStop = useCallback(() => {
    abortControllerRef.current?.abort();
  }, []);

  const sendMessage = useCallback(
    async (queryText: string) => {
      const trimmed = queryText.trim();
      if (!trimmed || isGenerating) return;

      const mode: 'streaming' | 'standard' = streamingEnabled ? 'streaming' : 'standard';
      setActiveStreamMode(mode);
      setIsGenerating(true);
      setCompletedSteps([]);
      setLiveElapsedMs(0);
      setActiveStageLabel(
        mode === 'streaming'
          ? 'Initializing GST Legal Research Engine...'
          : 'Generating GST legal advisory (Standard mode)...',
      );

      const userMsg: ChatMessage = {
        id: createUuid(),
        role: 'user',
        content: trimmed,
        timestamp: new Date().toISOString(),
        metadata: { user_role: userRole },
      };

      const pendingId = `pending-${createUuid()}`;
      const pendingAssistantMsg: ChatMessage = {
        id: pendingId,
        role: 'assistant',
        content: '',
        metadata: { stream_mode: mode },
      };

      setMessages((prev) => [...prev, userMsg, pendingAssistantMsg]);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      const tStart = performance.now();
      timerIntervalRef.current = window.setInterval(() => {
        setLiveElapsedMs(Math.round(performance.now() - tStart));
      }, 100);

      try {
        if (mode === 'streaming') {
          const seenKeys = new Set<string>();
          let finalAnswer = '';
          let finalEvidence = [] as ChatMessage['metadata']['evidence'];
          let finalResearchId: string | undefined;
          let finalNeedsClarification = false;
          let finalConfidence: number | null | undefined = null;
          let finalVerificationStatus: string | null | undefined = null;
          let finalSearchTiers: string[] = [];
          let finalNodeErrors: Array<Record<string, unknown>> = [];

          await apiClient.streamChat(
            {
              query: trimmed,
              conversation_id: conversationId,
              user_role: userRole,
              stream: true,
            },
            (ev) => {
              if (ev.event === 'started') {
                finalResearchId = ev.research_id;
                setActiveStageLabel('GST Legal Research Pipeline Active...');
              } else if (ev.event === 'heartbeat') {
                setActiveStageLabel(
                  `Researching GST sources & drafting advisory (${ev.elapsed_s}s)...`,
                );
              } else if (ev.event === 'step') {
                const key = `${ev.node}:${ev.tier ?? ''}`;
                const stageNumber = STAGE_ORDER[ev.node] ?? 0;
                if (!seenKeys.has(key)) {
                  seenKeys.add(key);
                  setCompletedSteps((prev) => [
                    ...prev,
                    {
                      key,
                      node: ev.node,
                      stageNumber,
                      label: ev.label,
                      tier: ev.tier,
                      completedAtMs: Math.round(performance.now() - tStart),
                    },
                  ]);
                }
                setActiveStageLabel(
                  stageNumber > 0 ? `Stage ${stageNumber}/6 · ${ev.label}` : ev.label,
                );
              } else if (ev.event === 'complete') {
                finalAnswer = ev.answer;
                finalEvidence = ev.evidence ?? [];
                finalResearchId = ev.research_id;
                finalNeedsClarification = ev.needs_clarification;
                finalConfidence = ev.confidence_score;
                finalVerificationStatus = ev.verification_status;
                finalSearchTiers = ev.search_tiers_used ?? [];
                finalNodeErrors = ev.node_errors ?? [];
              } else if (ev.event === 'error') {
                throw new Error(ev.detail || 'Unknown error during streaming');
              }
            },
            controller.signal,
          );

          const durationMs = Math.max(0, Math.round(performance.now() - tStart));
          let stageTimings: StageTiming[] = [];

          if (finalResearchId) {
            const session = await apiClient.getResearchSession(finalResearchId);
            if (session?.metadata?.execution_trace) {
              stageTimings = sumExecutionTraceDurationMs(
                session.metadata.execution_trace,
              ).stageTimings;
            }
            saveTimingForResearch(finalResearchId, durationMs, stageTimings, 'streaming');
          }

          if (!finalAnswer) {
            const history = await apiClient.getConversation(conversationId);
            const last = history[history.length - 1];
            if (last?.role === 'assistant') {
              finalAnswer = last.content;
            }
          }

          setMessages((prev) =>
            prev.map((m) =>
              m.id === pendingId
                ? {
                    ...m,
                    content: finalAnswer,
                    timestamp: new Date().toISOString(),
                    metadata: {
                      research_id: finalResearchId,
                      evidence: finalEvidence,
                      evidence_count: finalEvidence?.length ?? 0,
                      needs_clarification: finalNeedsClarification,
                      confidence_score: finalConfidence,
                      verification_status: finalVerificationStatus,
                      search_tiers_used: finalSearchTiers,
                      node_errors: finalNodeErrors,
                      duration_ms: durationMs,
                      stage_timings: stageTimings,
                      stream_mode: 'streaming',
                    },
                  }
                : m,
            ),
          );
        } else {
          const resp = await apiClient.sendChat(
            {
              query: trimmed,
              conversation_id: conversationId,
              user_role: userRole,
              stream: false,
            },
            controller.signal,
          );

          const durationMs = Math.max(0, Math.round(performance.now() - tStart));
          let stageTimings: StageTiming[] = [];

          if (resp.research_id) {
            const session = await apiClient.getResearchSession(resp.research_id);
            if (session?.metadata?.execution_trace) {
              stageTimings = sumExecutionTraceDurationMs(
                session.metadata.execution_trace,
              ).stageTimings;
            }
            saveTimingForResearch(resp.research_id, durationMs, stageTimings, 'standard');
          }

          setMessages((prev) =>
            prev.map((m) =>
              m.id === pendingId
                ? {
                    ...m,
                    content: resp.answer,
                    timestamp: new Date().toISOString(),
                    metadata: {
                      research_id: resp.research_id,
                      evidence: resp.evidence ?? [],
                      evidence_count: resp.evidence?.length ?? 0,
                      needs_clarification: resp.needs_clarification,
                      confidence_score: resp.confidence_score,
                      verification_status: resp.verification_status,
                      search_tiers_used: resp.search_tiers_used ?? [],
                      node_errors: resp.node_errors ?? [],
                      duration_ms: durationMs,
                      stage_timings: stageTimings,
                      stream_mode: 'standard',
                    },
                  }
                : m,
            ),
          );
        }

        void refreshBackendData();
      } catch (err) {
        const isAborted = err instanceof DOMException && err.name === 'AbortError';
        const durationMs = Math.max(0, Math.round(performance.now() - tStart));
        const errorText = isAborted
          ? 'Request cancelled by user.'
          : `Error: Failed to complete research — ${err instanceof Error ? err.message : String(err)}`;

        setMessages((prev) =>
          prev.map((m) =>
            m.id === pendingId
              ? {
                  ...m,
                  content: errorText,
                  metadata: {
                    ...m.metadata,
                    duration_ms: durationMs,
                  },
                }
              : m,
          ),
        );
      } finally {
        stopTimer();
        abortControllerRef.current = null;
        setIsGenerating(false);
        setActiveStageLabel('');
      }
    },
    [
      conversationId,
      isGenerating,
      refreshBackendData,
      stopTimer,
      streamingEnabled,
      userRole,
    ],
  );

  return {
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
  };
}
