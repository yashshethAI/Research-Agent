import { useEffect, useState, type FormEvent } from 'react';
import { BookOpen, ExternalLink, Gavel, GitBranch, Search } from 'lucide-react';
import { apiClient } from '../services/api';
import type { ProvisionHubResponse } from '../types/api';

interface ProvisionHubPanelProps {
  initialProvision?: string;
}

const QUICK_PROVISIONS = [
  'Section 16',
  'Section 17',
  'Section 54',
  'Section 73',
  'Rule 36',
  'Rule 86A',
];

export function ProvisionHubPanel({ initialProvision = 'Section 16' }: ProvisionHubPanelProps) {
  const [query, setQuery] = useState(initialProvision);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ProvisionHubResponse | null>(null);

  const loadProvision = async (target: string) => {
    const clean = target.trim();
    if (!clean) return;
    setLoading(true);
    setError(null);
    try {
      const resp = await apiClient.getProvisionHub(clean);
      setData(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed loading provision hub');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setQuery(initialProvision);
    void loadProvision(initialProvision);
  }, [initialProvision]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void loadProvision(query);
  };

  return (
    <div className="panel-scroll-region">
      <div className="panel-container">
        <div className="panel-card">
          <div className="panel-header-row">
            <div>
              <h3 className="panel-title">
                <BookOpen size={17} /> All-About Provision Hub
              </h3>
              <p className="panel-subtitle">
                Deterministic single-window lookup of operative statutory text, effective dates, linked circulars/notifications, and case viability.
              </p>
            </div>
          </div>

          <form className="provision-search-form" onSubmit={handleSubmit}>
            <input
              type="text"
              className="provision-search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Enter a GST Section or Rule (e.g., Section 16, Section 17(5), Rule 36)..."
            />
            <button type="submit" className="btn-primary" disabled={loading || !query.trim()}>
              <Search size={14} />
              <span>{loading ? 'Loading...' : 'Inspect'}</span>
            </button>
          </form>

          <div className="quick-chips-row">
            {QUICK_PROVISIONS.map((p) => (
              <button
                key={p}
                type="button"
                className={`quick-chip ${query.toLowerCase() === p.toLowerCase() ? 'active' : ''}`}
                onClick={() => {
                  setQuery(p);
                  void loadProvision(p);
                }}
              >
                {p}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <div className="banner banner-error" role="alert">
            {error}
          </div>
        )}

        {data && !data.db_available && (
          <div className="banner banner-warn">
            PostgreSQL + pgvector Knowledge DB is offline or disabled. Start the `postgres` container to query indexed provisions.
          </div>
        )}

        {data && data.db_available && (
          <div className="provision-sections-stack">
            <section className="panel-card">
              <h4 className="panel-section-heading">
                Operative Statutory Units ({data.parent_units.length})
              </h4>
              {data.parent_units.length === 0 ? (
                <p className="panel-empty">
                  No indexed statutory units matched <code>{data.provision}</code> yet. Run{' '}
                  <code>scripts/sync_gst_corpus.py --crawl</code> to ingest official sources.
                </p>
              ) : (
                <div className="provision-list">
                  {data.parent_units.map((u) => (
                    <article key={u.parent_id} className="provision-item-card">
                      <div className="provision-item-top">
                        <strong>{u.section_or_rule || u.heading || u.title}</strong>
                        <span className="tier-pill tier-official">{u.doc_type}</span>
                      </div>
                      {u.effective_date_note && (
                        <div className="effective-note">Effective: {u.effective_date_note}</div>
                      )}
                      <pre className="provision-body-text">{u.full_content}</pre>
                      <a
                        className="evidence-title-link"
                        href={u.url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <span>{u.title}</span>
                        <ExternalLink size={12} />
                      </a>
                    </article>
                  ))}
                </div>
              )}
            </section>

            <section className="panel-card">
              <h4 className="panel-section-heading">
                <GitBranch size={15} /> Linked Notifications, Circulars &amp; Rules ({data.links.length})
              </h4>
              {data.links.length === 0 ? (
                <p className="panel-empty">No cross-referenced instruments indexed yet for this provision.</p>
              ) : (
                <ul className="graph-links-list">
                  {data.links.map((lnk, idx) => (
                    <li key={`${lnk.source_entity}-${lnk.target_entity}-${idx}`} className="graph-link-row">
                      <span className="link-rel-pill">{lnk.relation_type}</span>
                      <span>
                        <code>{lnk.source_entity}</code> → <code>{lnk.target_entity}</code>
                      </span>
                      {(lnk.target_url || lnk.provenance_url) && (
                        <a
                          href={lnk.target_url || lnk.provenance_url || '#'}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="evidence-title-link"
                        >
                          Source <ExternalLink size={12} />
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="panel-card">
              <h4 className="panel-section-heading">
                <Gavel size={15} /> Judicial Precedents &amp; Viability ({data.case_laws.length})
              </h4>
              {data.case_laws.length === 0 ? (
                <p className="panel-empty">No indexed judicial orders matched this provision yet.</p>
              ) : (
                <ul className="graph-links-list">
                  {data.case_laws.map((c) => (
                    <li key={c.doc_id} className="graph-link-row">
                      <span
                        className={`tier-pill ${
                          c.viability_status === 'overruled' || c.viability_status === 'reversed'
                            ? 'tier-viability-warn'
                            : c.viability_status === 'affirmed'
                              ? 'tier-secondary'
                              : 'tier-neutral'
                        }`}
                      >
                        {(c.viability_status || 'unverified').toUpperCase()}
                      </span>
                      <a href={c.url} target="_blank" rel="noopener noreferrer" className="evidence-title-link">
                        <span>{c.title}</span>
                        <ExternalLink size={12} />
                      </a>
                      {c.viability_notes && <span className="panel-muted">{c.viability_notes}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
