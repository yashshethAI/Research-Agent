import type { StageTiming } from '../types/api';

const TIMING_STORAGE_KEY = 'gst_copilot_response_timings_v1';

interface StoredTimingRecord {
  durationMs: number;
  stageTimings?: StageTiming[];
  streamMode?: 'streaming' | 'standard';
  savedAt: number;
}

/** Formats milliseconds into ChatGPT/Gemini-style human-readable duration (e.g. "4.2s", "1m 14s"). */
export function formatDuration(ms: number | null | undefined, live = false): string {
  if (ms === null || ms === undefined || Number.isNaN(ms) || ms < 0) {
    return '';
  }
  const totalSeconds = ms / 1000;
  if (totalSeconds < 60) {
    return `${totalSeconds.toFixed(1)}s`;
  }
  const minutes = Math.floor(totalSeconds / 60);
  const remainingSeconds = live
    ? (totalSeconds % 60).toFixed(1)
    : Math.round(totalSeconds % 60);
  return `${minutes}m ${remainingSeconds}s`;
}

export function formatStageBreakdownTooltip(stageTimings?: StageTiming[]): string | undefined {
  if (!stageTimings || stageTimings.length === 0) {
    return undefined;
  }
  return stageTimings
    .map((s) => `${s.node}: ${formatDuration(s.duration_ms)}`)
    .join(' · ');
}

function readTimingStore(): Record<string, StoredTimingRecord> {
  try {
    const raw = localStorage.getItem(TIMING_STORAGE_KEY);
    if (!raw) return {};
    return JSON.parse(raw) as Record<string, StoredTimingRecord>;
  } catch {
    return {};
  }
}

export function saveTimingForResearch(
  researchId: string,
  durationMs: number,
  stageTimings?: StageTiming[],
  streamMode?: 'streaming' | 'standard',
): void {
  if (!researchId || durationMs < 0) return;
  try {
    const store = readTimingStore();
    store[researchId] = {
      durationMs,
      stageTimings,
      streamMode,
      savedAt: Date.now(),
    };
    const entries = Object.entries(store);
    if (entries.length > 200) {
      entries.sort((a, b) => b[1].savedAt - a[1].savedAt);
      const trimmed = Object.fromEntries(entries.slice(0, 200));
      localStorage.setItem(TIMING_STORAGE_KEY, JSON.stringify(trimmed));
      return;
    }
    localStorage.setItem(TIMING_STORAGE_KEY, JSON.stringify(store));
  } catch {
    // Ignore storage quota errors
  }
}

export function getSavedTimingForResearch(researchId?: string): StoredTimingRecord | null {
  if (!researchId) return null;
  const store = readTimingStore();
  return store[researchId] ?? null;
}

export function sumExecutionTraceDurationMs(
  trace?: Array<{ node: string; tier?: string; status?: string; duration_ms?: number }>,
): { totalMs: number | null; stageTimings: StageTiming[] } {
  if (!trace || trace.length === 0) {
    return { totalMs: null, stageTimings: [] };
  }
  let total = 0;
  const stageTimings: StageTiming[] = [];
  for (const entry of trace) {
    if (typeof entry.duration_ms === 'number' && entry.duration_ms >= 0) {
      total += entry.duration_ms;
      stageTimings.push({
        node: entry.node,
        duration_ms: entry.duration_ms,
        tier: entry.tier,
        status: entry.status,
      });
    }
  }
  return {
    totalMs: stageTimings.length > 0 ? total : null,
    stageTimings,
  };
}
