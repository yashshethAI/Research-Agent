import { useCallback, useEffect, useState } from 'react';
import { BarChart3, CheckCircle2, Database, RefreshCw } from 'lucide-react';
import { apiClient } from '../services/api';
import type { KnowledgeCoverageResponse, KnowledgeStatusResponse } from '../types/api';

export function CoveragePanel() {
  const [status, setStatus] = useState<KnowledgeStatusResponse | null>(null);
  const [coverage, setCoverage] = useState<KnowledgeCoverageResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [s, c] = await Promise.all([
        apiClient.getKnowledgeStatus(),
        apiClient.getKnowledgeCoverage(),
      ]);
      setStatus(s);
      setCoverage(c);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const buckets = coverage
    ? [
        { label: 'Core CGST Act Sections', data: coverage.sections },
        { label: 'Core CGST Rules', data: coverage.rules },
        { label: 'Flagship Rate & RCM Notifications', data: coverage.flagship_notifications },
      ]
    : [];

  return (
    <div className="panel-scroll-region">
      <div className="panel-container">
        <div className="panel-card">
          <div className="panel-header-row">
            <div>
              <h3 className="panel-title">
                <BarChart3 size={17} /> Corpus &amp; Statutory Coverage
              </h3>
              <p className="panel-subtitle">
                Live health of PostgreSQL + pgvector index, OpenAI-compatible embeddings, official crawl frontier, and GST manifest completeness.
              </p>
            </div>
            <button type="button" className="action-btn" onClick={() => void refresh()} disabled={loading}>
              <RefreshCw size={13} className={loading ? 'spin' : ''} />
              <span>{loading ? 'Refreshing...' : 'Refresh'}</span>
            </button>
          </div>

          {status && (
            <div className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-label">Indexed Documents</span>
                <strong className="kpi-value">{status.documents}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Parent Legal Units</span>
                <strong className="kpi-value">{status.parent_units}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Retrieval Chunks</span>
                <strong className="kpi-value">{status.chunks}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Vector Embeddings</span>
                <strong className="kpi-value">
                  {status.embedded_chunks} / {status.chunks}
                </strong>
                <span className="kpi-sub">
                  {status.embedding_configured
                    ? `${status.embedding_model || 'Configured'} (${status.embedding_dimensions}d)`
                    : 'Lexical FTS only (set EMBEDDING_BASE_URL)'}
                </span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Graph Links</span>
                <strong className="kpi-value">{status.provision_links}</strong>
              </div>
            </div>
          )}
        </div>

        {coverage && !coverage.reachable && (
          <div className="banner banner-warn">
            <Database size={16} />
            <span>{coverage.message || 'PostgreSQL + pgvector is currently unreachable.'}</span>
          </div>
        )}

        {coverage && coverage.reachable && (
          <>
            <section className="panel-card">
              <h4 className="panel-section-heading">Statutory Manifest Coverage</h4>
              <div className="coverage-buckets">
                {buckets.map(({ label, data }) => (
                  <div key={label} className="coverage-bucket-card">
                    <div className="coverage-bucket-top">
                      <strong>{label}</strong>
                      <span>
                        {data.covered_count ?? data.covered.length} / {data.expected} ({data.coverage_pct}%)
                      </span>
                    </div>
                    <div className="progress-track">
                      <div
                        className="progress-fill"
                        style={{ width: `${Math.min(100, Math.max(0, data.coverage_pct))}%` }}
                      />
                    </div>
                    {data.missing.length > 0 ? (
                      <div className="missing-pills">
                        <span className="panel-muted">Missing:</span>
                        {data.missing.slice(0, 14).map((m) => (
                          <code key={m} className="missing-pill">
                            {m}
                          </code>
                        ))}
                        {data.missing.length > 14 && (
                          <span className="panel-muted">+{data.missing.length - 14} more</span>
                        )}
                      </div>
                    ) : (
                      <div className="panel-ok-inline">
                        <CheckCircle2 size={13} /> All manifest items covered
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            <section className="panel-card">
              <h4 className="panel-section-heading">Official Crawl Frontier Status</h4>
              {Object.keys(coverage.crawl_status).length === 0 ? (
                <p className="panel-empty">
                  No crawled URLs recorded yet. Run{' '}
                  <code>.\venv\Scripts\python.exe scripts\sync_gst_corpus.py --crawl --use-defaults</code>.
                </p>
              ) : (
                <div className="crawl-status-grid">
                  {Object.entries(coverage.crawl_status).map(([st, count]) => (
                    <div key={st} className="crawl-stat-pill">
                      <span className="crawl-stat-key">{st}</span>
                      <strong>{count}</strong>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
}
