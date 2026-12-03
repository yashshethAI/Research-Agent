import { useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Database,
  ExternalLink,
  FileCheck2,
  ShieldCheck,
} from 'lucide-react';
import type { EvidenceRecord } from '../types/api';

interface EvidenceGridProps {
  evidence: EvidenceRecord[];
  confidenceScore?: number | null;
  verificationStatus?: string | null;
  onInspectProvision?: (provision: string) => void;
}

const TIER_META: Record<string, { label: string; className: string }> = {
  official: { label: 'Tier 1 · Official', className: 'tier-official' },
  verified_secondary: { label: 'Tier 2 · Verified Secondary', className: 'tier-secondary' },
  unverified_fallback: { label: 'Tier 3 · Unverified Fallback', className: 'tier-fallback' },
};

export function EvidenceGrid({
  evidence,
  confidenceScore,
  verificationStatus,
  onInspectProvision,
}: EvidenceGridProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  if (!evidence || evidence.length === 0) {
    return null;
  }

  return (
    <section className="evidence-inline-section" aria-label="Retrieved Legal Evidence">
      <button
        type="button"
        className="evidence-toggle-header"
        aria-expanded={isExpanded}
        onClick={() => setIsExpanded((prev) => !prev)}
      >
        <div className="evidence-heading">
          {isExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
          <FileCheck2 size={15} />
          <span>Retrieved Legal Evidence ({evidence.length} Sources)</span>
        </div>

        <div className="evidence-badges">
          {confidenceScore !== null && confidenceScore !== undefined && (
            <span className="metric-badge confidence">
              <ShieldCheck size={13} />
              Confidence: {confidenceScore}/100
            </span>
          )}
          {verificationStatus &&
            verificationStatus !== 'SKIPPED' &&
            verificationStatus !== 'NOT_RUN' && (
              <span className="metric-badge audit">Audit: {verificationStatus}</span>
            )}
        </div>
      </button>

      {isExpanded && (
        <div className="evidence-grid">
          {evidence.map((item, idx) => {
            const srcId = item.source_id || `SRC-${String(idx + 1).padStart(3, '0')}`;
            const title = item.title || 'Official Source';
            const url = item.url || '#';
            const authority = item.authority || 'GST Authority';
            const sectionOrRule = item.section_or_rule || 'General Law';
            const excerpt = (item.excerpt || '').trim();
            const shaPrefix = (item.sha256_hash || '').slice(0, 12);
            const tier = item.source_tier || 'official';
            const fetchStatus = item.fetch_status || 'fetched';
            const tierInfo = TIER_META[tier] || { label: 'Source', className: 'tier-neutral' };
            const isLocalHybrid = Boolean(item.parent_id) || typeof item.rrf_score === 'number';
            const isOverruled =
              Boolean(item.viability_status) &&
              ['overruled', 'reversed', 'superseded_by_statute'].includes(
                String(item.viability_status).toLowerCase(),
              );

            return (
              <article key={`${srcId}-${idx}`} className="evidence-card">
                <div className="evidence-card-top">
                  <div className="evidence-card-tags">
                    <span className="src-id-pill">{srcId}</span>
                    <span className={`tier-pill ${tierInfo.className}`}>
                      {tierInfo.label} ({fetchStatus})
                    </span>
                    {isLocalHybrid && (
                      <span className="tier-pill tier-hybrid" title="Retrieved from local PostgreSQL + pgvector">
                        <Database size={10} /> Tier 0 · PG Hybrid
                      </span>
                    )}
                    {isOverruled && (
                      <span className="tier-pill tier-viability-warn">
                        <AlertTriangle size={10} /> {String(item.viability_status).toUpperCase()}
                      </span>
                    )}
                  </div>
                  {shaPrefix && (
                    <code className="sha-pill" title={`SHA-256: ${item.sha256_hash}`}>
                      {shaPrefix}
                    </code>
                  )}
                </div>

                <a
                  className="evidence-title-link"
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span>{title}</span>
                  <ExternalLink size={13} />
                </a>

                <div className="evidence-meta-line">
                  <span>
                    <strong>Authority:</strong> {authority}
                  </span>
                  <span>
                    <strong>Provisions:</strong>{' '}
                    {onInspectProvision && /^(?:Section|Rule)\s+\d+/i.test(sectionOrRule) ? (
                      <button
                        type="button"
                        className="provision-link-btn"
                        onClick={() => onInspectProvision(sectionOrRule)}
                        title="Open in All-About Provision Hub"
                      >
                        <code>{sectionOrRule}</code>
                      </button>
                    ) : (
                      <code>{sectionOrRule}</code>
                    )}
                  </span>
                </div>

                {excerpt && <p className="evidence-excerpt">{excerpt}</p>}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
