import { useRef, type KeyboardEvent } from 'react';
import { Send, Square, Zap } from 'lucide-react';
import type { UserRole } from '../types/api';

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  isGenerating: boolean;
  streamingEnabled: boolean;
  onToggleStreaming: () => void;
  userRole: UserRole;
  onChangeUserRole: (role: UserRole) => void;
}

const ROLES: UserRole[] = [
  'Professional',
  'Intern / Article Assistant',
  'Partner / Counsel',
];

export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  isGenerating,
  streamingEnabled,
  onToggleStreaming,
  userRole,
  onChangeUserRole,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!isGenerating && value.trim()) {
        onSubmit();
      }
    }
  };

  return (
    <div className="composer-wrapper">
      <div className="composer-box">
        <textarea
          ref={textareaRef}
          className="composer-textarea"
          rows={2}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Enter your GST query, dispute, or compliance issue... (Enter to send, Shift+Enter for new line)"
          disabled={isGenerating}
        />

        <div className="composer-toolbar">
          <div className="composer-controls-left">
            <button
              type="button"
              className={`stream-toggle-btn ${streamingEnabled ? 'active' : ''}`}
              onClick={onToggleStreaming}
              disabled={isGenerating}
              aria-pressed={streamingEnabled}
              title={
                streamingEnabled
                  ? 'Streaming ON: live SSE progress updates (/api/v1/chat/stream)'
                  : 'Streaming OFF: single JSON response (/api/v1/chat)'
              }
            >
              <Zap size={13} />
              <span>Streaming: {streamingEnabled ? 'ON' : 'OFF'}</span>
            </button>

            <label className="role-select-label">
              <span>Persona:</span>
              <select
                className="role-select"
                value={userRole}
                onChange={(e) => onChangeUserRole(e.target.value as UserRole)}
                disabled={isGenerating}
              >
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="composer-controls-right">
            {isGenerating ? (
              <button
                type="button"
                className="stop-btn"
                onClick={onStop}
                title="Cancel active research request"
              >
                <Square size={13} />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="button"
                className="send-btn"
                onClick={onSubmit}
                disabled={!value.trim()}
              >
                <Send size={14} />
                <span>Ask Copilot</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
