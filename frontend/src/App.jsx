import { useEffect, useMemo, useState } from "react";
import { api } from "./services/api";
import "./App.css";

function App() {
  const [backendPatients, setBackendPatients] = useState([]);
  const [selectedPatientReport, setSelectedPatientReport] = useState(null);
  const [selectedPatientId, setSelectedPatientId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [apiError, setApiError] = useState("");
  const [copyMessage, setCopyMessage] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [activeNav, setActiveNav] = useState("patients");
  const [cdsCards, setCdsCards] = useState([]);
  const [cdsLoading, setCdsLoading] = useState([]);
  const [cdsError, setCdsError] = useState([]);

  useEffect(() => {
    let cancelled = false;

    async function loadPatients() {
      try {
        setLoading(true);
        setApiError("");
        const data = await api.getPatients();
        if (!cancelled) {
          setBackendPatients(data.patients ?? []);
        }
      } catch (error) {
        if (!cancelled) {
          setApiError(
            error instanceof Error ? error.message : "Could not load patients.",
          );
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    loadPatients();

    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const patientCount = backendPatients.length;
  const totalGapCount = useMemo(
    () =>
      backendPatients.reduce(
        (total, patient) => total + (patient.gap_count ?? 0),
        0,
      ),
    [backendPatients],
  );
  const patientsWithGaps = useMemo(
    () => backendPatients.filter((patient) => patient.gap_count > 0).length,
    [backendPatients],
  );

  async function openPatient(patientId) {
    setSelectedPatientId(patientId);
    setSelectedPatientReport(null);

    setCdsCards([]);
    setCdsError("");
    setCdsLoading(true);

    setLoading(true);
    setApiError("");

    try {
      const [reportResult, cdsResult] = await Promise.allSettled([
        Promise.resolve(patientId),
        api.runPatientViewHook(patientId),
      ]);
      if (reportResult.status === "fulfilled") {
        setSelectedPatientReport(reportResult.value);

        setActiveNav("briefs");
        document.getElementById("briefs")?.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
      } else {
        throw reportResult.reason;
      }
      if (cdsResult.status === "fulfilled") {
            const response = cdsResult.value;
            setCdsCards(
              Array.isArray(response.cards) ? response.cards : []
            );
      } else {
        setCdsError(
          cdsResult.reason instanceof Error
            ? cdsResult.reason.message
            : "Could not load CDS recommendations."
        );
      }
    } catch (error) {
      setApiError(
        error instanceof Error
          ? error.message
          : "Could not load this patient's care-gap report.",
      );
    } finally {
      setLoading(false);
      setCdsLoading(false);
    }
  }

  async function copyReport() {
    if (!selectedPatientReport) return;

    const gaps = selectedPatientReport.care_gaps ?? [];
    const text = [
      `Patient ${selectedPatientId} care-gap report`,
      `As of: ${selectedPatientReport.as_of}`,
      `Reported gaps: ${selectedPatientReport.gap_count}`,
      ...gaps.map(
        (gap) =>
          `- ${gap.title} (${gap.rule_id}; ${gap.status})\n  Evidence: ${JSON.stringify(gap.evidence ?? {})}`,
      ),
    ].join("\n");

    try {
      await navigator.clipboard.writeText(text);
      setCopyMessage("Report copied.");
    } catch {
      setCopyMessage("Clipboard access is unavailable in this browser.");
    }
    window.setTimeout(() => setCopyMessage(""), 3000);
  }

  const navTo = (id) => {
    setActiveNav(id);
    document.getElementById(id)?.scrollIntoView({
      behavior: "smooth",
      block: "start",
    });
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a
          className="brand"
          href="#top"
          onClick={() => setActiveNav("patients")}
          aria-label="ASM HF home"
        >
          <span className="brand-mark">A</span>
          <span className="brand-copy">
            <strong>
              ASM<span className="brand-dot">.</span>HF
            </strong>
            <small>PRE-VISIT REVIEW</small>
          </span>
        </a>
        <div className="sidebar-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          <button
            className={activeNav === "patients" ? "nav-link active" : "nav-link"}
            onClick={() => navTo("patients")}
          >
            <span className="nav-icon">▦</span> Patients
            <span className="nav-count">{patientCount}</span>
          </button>
          <button
            className={activeNav === "panel" ? "nav-link active" : "nav-link"}
            onClick={() => navTo("panel")}
          >
            <span className="nav-icon">◫</span> Population summary
          </button>
          <button
            className={activeNav === "briefs" ? "nav-link active" : "nav-link"}
            onClick={() => navTo("briefs")}
          >
            <span className="nav-icon">≡</span> Care-gap report
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="local-badge">
            <span className="local-indicator" />
            {apiError
              ? "BACKEND UNAVAILABLE"
              : loading && backendPatients.length === 0
                ? "CONNECTING"
                : "BACKEND CONNECTED"}
          </div>
          <p>Patient records and care-gap reports are loaded from the local synthetic FHIR backend.</p>
        </div>
      </aside>

      <main className="main-content" id="top">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>Pre-visit review</strong>
          </div>
          <div className="topbar-right">
            <span className="date-chip">
              ASM launch <b>Jan 1, 2027</b>
            </span>
            <span className="avatar">HF</span>
          </div>
        </header>

        <div className="content-wrap">
          <section className="hero">
            <div className="hero-copy">
              <div className="eyebrow">
                <span className="eyebrow-dot" /> HEART FAILURE CARE WORKSPACE
              </div>
              <h1>Pre-visit review</h1>
              <p>
                Review synthetic patient records and care gaps detected by the
                backend.
              </p>
            </div>
            <div className="hero-aside">
              <span className="hero-aside-icon">✳</span>
              <span>
                Data source
                <br />
                <strong>Synthetic FHIR</strong>
              </span>
            </div>
          </section>

          <div className="privacy-callout">
            <span className="privacy-icon" aria-hidden="true">
              ◇
            </span>
            <div>
              <strong>Prototype using synthetic data</strong>
              <p>
                The frontend requests patient and care-gap data from the local
                backend. Do not connect real patient data; this prototype has
                no authentication.
              </p>
            </div>
          </div>
          <div className="caution-callout">
            <span className="caution-mark">!</span>
            <p>
              Decision support prototype only. Quality measure results may be
              uncalculable without validated value sets. This is not clinical
              or financial advice.
            </p>
          </div>

          {apiError && (
            <div className="api-error" role="alert">
              <span>{apiError}</span>
              <button
                className="button button-outline"
                onClick={() =>
                  selectedPatientId
                    ? openPatient(selectedPatientId)
                    : setReloadKey((key) => key + 1)
                }
                type="button"
              >
                Retry
              </button>
            </div>
          )}
          <section className="section-block" id="patients">
            <div className="section-heading">
              <div>
                <div className="section-kicker">FHIR PATIENT DATA</div>
                <h2>Select a patient</h2>
                <p>Choose a patient from the ingested synthetic FHIR dataset.</p>
              </div>
            </div>

            {loading && <p>Loading patients...</p>}
            {apiError && <p className="form-error">{apiError}</p>}

            <div className="form-group">
              <label className="field">
                <span>Available patients</span>
                <select
                  value={selectedPatientId ?? ""}
                  onChange={(event) => {
                    if (event.target.value) {
                      openPatient(event.target.value);
                    }
                  }}
                >
                  <option value="">Select a patient</option>
                  {backendPatients.map((patient) => (
                    <option
                      key={patient.patient_id}
                      value={patient.patient_id}
                    >
                      {patient.patient_id}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </section>
          <section className="section-block panel-section" id="panel">
            <div className="section-heading">
              <div>
                <div className="section-kicker">AT A GLANCE</div>
                <h2>
                  Population summary{" "}
                  <span className="patient-id-cell">{patientCount}</span>
                </h2>
                <p>Counts returned from the backend patient endpoint.</p>
              </div>
            </div>
            <div className="summary-grid">
              <article className="summary-card summary-card-open">
                <div className="summary-card-top">
                  <span className="summary-icon">!</span>
                  <span>REPORTED CARE GAPS</span>
                </div>
                <strong>{totalGapCount}</strong>
                <small>Across backend-listed patients</small>
              </article>
              <article className="summary-card">
                <div className="summary-card-top">
                  <span className="summary-icon summary-icon-blue">▦</span>
                  <span>PATIENTS</span>
                </div>
                <strong>{patientCount}</strong>
                <small>Loaded from synthetic FHIR</small>
              </article>
              <article className="summary-card summary-card-green">
                <div className="summary-card-top">
                  <span className="summary-icon summary-icon-green">✓</span>
                  <span>PATIENTS WITH GAPS</span>
                </div>
                <strong>{patientsWithGaps}</strong>
                <small>Per backend gap counts</small>
              </article>
            </div>
          </section>

          <section className="section-block briefs-section" id="briefs">
            <div className="section-heading">
              <div>
                <div className="section-kicker">BACKEND-GENERATED RESULTS</div>
                <h2>Patient care-gap report</h2>
                <p>
                  Findings below come from the selected patient’s backend
                  report.
                </p>
              </div>
              {selectedPatientReport && (
                <span className="step-pill">
                  <span>{selectedPatientReport.gap_count}</span> REPORTED GAPS
                </span>
              )}
            </div>

            {loading && selectedPatientId ? (
              <div className="empty-briefs" role="status">
                <span className="empty-brief-icon">…</span>
                <div>
                  <strong>Loading patient report</strong>
                  <p>Waiting for the backend response.</p>
                </div>
              </div>
            ) : !selectedPatientReport ? (
              <div className="empty-briefs">
                <span className="empty-brief-icon">≡</span>
                <div>
                  <strong>No patient selected</strong>
                  <p>Select a patient above to load their report.</p>
                </div>
              </div>
            ) : (
              <article className="brief-card">
                <header className="brief-header">
                  <div className="brief-patient">
                    <span className="patient-avatar">
                      {selectedPatientId.slice(0, 2).toUpperCase()}
                    </span>
                    <div>
                      <strong>{selectedPatientId}</strong>
                      <span>
                        Report as of {selectedPatientReport.as_of}
                        {selectedPatientReport.heart_failure_cohort_member !==
                          undefined && (
                          <>
                            <i />
                            HF cohort:{" "}
                            {selectedPatientReport.heart_failure_cohort_member
                              ? "Yes"
                              : "No"}
                          </>
                        )}
                      </span>
                    </div>
                  </div>
                  <span
                    className={`brief-gap-count ${selectedPatientReport.gap_count > 0 ? "has-gaps" : ""}`}
                  >
                    {selectedPatientReport.gap_count} REPORTED
                  </span>
                </header>

                {(selectedPatientReport.care_gaps ?? []).length === 0 ? (
                  <div className="empty-panel report-empty">
                    <strong>No care gaps in this report</strong>
                    <span>
                      This means the backend returned no gap entries; it does
                      not certify that all quality measures were calculable or
                      met.
                    </span>
                  </div>
                ) : (
                  <div className="brief-findings">
                    {selectedPatientReport.care_gaps.map((gap, index) => (
                      <div
                        className="finding backend-finding"
                        key={gap.gap_id || `${gap.rule_id}-${index}`}
                      >
                        <span
                          className="status-icon status-icon-action"
                          aria-hidden="true"
                        >
                          !
                        </span>
                        <span className="finding-tag">
                          {gap.category || gap.rule_id}
                        </span>
                        <div className="finding-copy">
                          <strong>{gap.title}</strong>
                          <p>{gap.rule_id}</p>
                          {gap.evidence && (
                            <details className="gap-evidence">
                              <summary>Evidence returned by backend</summary>
                              <pre>
                                {JSON.stringify(gap.evidence, null, 2)}
                              </pre>
                            </details>
                          )}
                        </div>
                        <span className="finding-status">
                          {(gap.status || "unknown").toUpperCase()}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
                <section className="cds-section">
                  <div className="cds-section-heading">
                    <h3>CDS Hooks recommendations</h3>
                    <span className="section-kicker">PATIENT-VIEW RESPONSE</span>
                  </div>
                  {cdsLoading ? (
                    <div className="cds-loading" role="status">
                      <span className="cds-loading-icon">…</span>
                      <div>
                        <strong>Loading CDS recommendations</strong>
                      </div>
                    </div>
                  ) : cdsError ? (
                    <div className="cds-error" role="alert">
                      <strong>CDS Hooks unavailable</strong>
                      <span>{cdsError}</span>
                    </div>
                  ) : cdsCards.length === 0 ? (
                    <div className="cds-empty">
                      <strong>No CDS recommendations returned</strong>
                      <span>The patient-view hook completed without returning any decision-support cards.</span>
                    </div>
                  ) : (
                    <div className="cds-card-list">
                      {cdsCards.map((card, index) => (
                        <article className={`cds-card cds-${card.indicator || "info"}`} key={card.uuid || index}>
                          <div className="cds-card-header">
                            <span className="cds-card-indicator" aria-hidden="true">
                              {card.indicator === "warning" ? "⚠" : card.indicator === "critical" ? "✖" : "ℹ"}
                            </span>
                            <h4>{card.summary}</h4>
                          </div>
                          {card.detail && <p>{card.detail}</p>}
                          {card.source && (
                            <div className="cds-card-source">
                              Source: {card.source.label || card.source.url}
                            </div>
                          )}
                        </article>
                      ))}
                    </div>
                  )}
                </section>
                <footer className="brief-footer">
                  <span>
                    Results are returned by the synthetic-data care-gap
                    backend.
                  </span>
                  <button
                    className="button button-small"
                    onClick={copyReport}
                    type="button"
                  >
                    <span>▣</span> Copy report
                  </button>
                </footer>
              </article>
            )}
            <span className="copy-feedback" role="status">
              {copyMessage}
            </span>
          </section>

          <section className="facts-card">
            <div className="facts-heading">
              <span className="facts-icon">i</span>
              <div>
                <strong>Model facts &amp; limitations</strong>
                <p>Keep this prototype in context</p>
              </div>
            </div>
            <div className="facts-content">
              <p>
                <strong>Quality measures:</strong> Q492 (claims-based,
                risk-standardized cardiovascular admissions), Q008
                (beta-blocker for LVSD), Q005 (ACEi / ARB / ARNI for LVSD), Q236
                (blood pressure control), and Q377 (functional status; eCQM
                with supported instruments such as KCCQ / MLHFQ).
              </p>
              <p>
                <strong>Other model areas:</strong> Improvement activities
                include HRSN screening and primary-care connection; collaborative
                care includes a care arrangement. Episode-based cost is
                calculated by CMS from claims and is not estimated here.
              </p>
              <p>
                <strong>Reference framing from the supplied brief:</strong>{" "}
                quality 50% / cost 50%. This prototype does not calculate
                either score. Q492 and episode-based cost depend on CMS
                claims-based methods.
              </p>
              <p>
                <strong>Important:</strong> The UI displays backend results and
                does not determine official CMS performance. Eligibility,
                exclusions, reporting periods, value sets, claims attribution,
                and proposed CY2027 changes require independent verification.
              </p>
            </div>
          </section>
          <footer className="page-footer">
            <span>
              ASM.HF <i /> Pre-visit review prototype
            </span>
            <span>
              Synthetic backend data <i className="footer-green-dot" /> API
              connected
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
