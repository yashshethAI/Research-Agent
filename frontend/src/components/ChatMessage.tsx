import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Check,
  Clock,
  Copy,
  Loader2,
  Scale,
  User,
  Zap,
} from 'lucide-react';
import type { ChatMessage as ChatMessageType, PipelineStepItem } from '../types/api';
import { formatDuration, formatStageBreakdownTooltip } from '../utils/timing';
import { EvidenceGrid } from './EvidenceGrid';

interface ChatMessageProps {
  message: ChatMessageType;
  isGenerating?: boolean;
  liveElapsedMs?: number;
  activeStageLabel?: string;
  completedSteps?: PipelineStepItem[];
  streamMode?: 'streaming' | 'standard';
  onInspectProvision?: (provision: string) => void;
}

export function ChatMessage({
  message,
  isGenerating = false,
  liveElapsedMs = 0,
  activeStageLabel,
  completedSteps = [],
  streamMode = 'streaming',
  onInspectProvision,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);

  const isUser = message.role === 'user';
  const metadata = message.metadata || {};
  const durationMs = metadata.duration_ms;
  const stageTooltip = formatStageBreakdownTooltip(metadata.stage_timings);
  const evidence = metadata.evidence ?? [];

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failures
    }
  };

  if (isUser) {
    return (
      <div className="message-row user-row">
        <div className="message-avatar user-avatar" aria-hidden="true">
          <User size={16} />
        </div>
        <div className="user-bubble">
          <p className="user-text">{message.content}</p>
        </div>
      </div>
    );
  }

  const formattedDuration = formatDuration(durationMs);

  return (
    <div className="message-row assistant-row">
      <div className="message-avatar assistant-avatar" aria-hidden="true">
        <Scale size={16} />
      </div>

      <div className="assistant-body">
        {/* Inline live generation status + ChatGPT/Gemini-style timer (no dropdown) */}
        {isGenerating ? (
          <div className="live-progress-inline" role="status" aria-live="polite">
            <div className="live-progress-top">
              <span className="live-spinner">
                <Loader2 size={14} className="spin" />
              </span>
              <span className="live-stage-text">
                {activeStageLabel ||
                  (streamMode === 'streaming'
                    ? 'Initializing GST Legal Research Engine...'
                    : 'Generating GST legal advisory (Standard mode)...')}
              </span>
              <span className="timer-pill live">
                <Clock size={12} />
                {formatDuration(liveElapsedMs, true)}
              </span>
            </div>

            {completedSteps.length > 0 && (
              <div className="inline-steps-trail">
                {completedSteps.map((step) => (
                  <span key={step.key} className="inline-step-chip">
                    <Check size={11} />
                    <span>
                      Stage {step.stageNumber}/6: {step.label}
                    </span>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="assistant-meta-top">
            <span className="assistant-label">GST Practice Copilot</span>
            {formattedDuration && (
              <span
                className="timer-pill completed"
                title={
                  stageTooltip
                    ? `Response generated in ${formattedDuration} (${stageTooltip})`
                    : `Response generated in ${formattedDuration}`
                }
              >
                <Clock size={12} />
                <span>Generated in {formattedDuration}</span>
              </span>
            )}
            {metadata.stream_mode === 'streaming' && (
              <span className="mode-pill">
                <Zap size={11} />
                Streamed
              </span>
            )}
          </div>
        )}

        {/* Direct inline markdown advisory (never inside a dropdown) */}
        {message.content && (
          <div className="markdown-content">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ href, children }) => (
                  <a href={href} target="_blank" rel="noopener noreferrer">
                    {children}
                  </a>
                ),
              }}
            >
              {message.content}
            </ReactMarkdown>
          </div>
        )}

        {/* Inline flat evidence cards (no expander dropdown) */}
        {!isGenerating && evidence.length > 0 && (
          <EvidenceGrid
            evidence={evidence}
            confidenceScore={metadata.confidence_score}
            verificationStatus={metadata.verification_status}
            onInspectProvision={onInspectProvision}
          />
        )}

        {/* Footer actions */}
        {!isGenerating && message.content && (
          <div className="assistant-actions">
            <button type="button" className="action-btn" onClick={handleCopy}>
              {copied ? <Check size={13} /> : <Copy size={13} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
