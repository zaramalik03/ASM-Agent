import { useEffect, useMemo, useRef, useState } from "react";
import "./App.css";
import ManualPanel from "./ManualPanel.jsx";
import {
  patientName,
  patientOptionLabel,
  renderBriefText,
  entryFromBackendReport,
  formForBackendPatient,
  upsertEntry,
} from "./previsitReview.js";

// Connect the patient screen to synthetic FHIR reports, display patient names, and add the review-panel workflow
const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

async function request(endpoint, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers: {
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
    });
  } catch {
    throw new Error("Backend unavailable. Check that it is running and that VITE_API_BASE_URL and allowed origins are correct.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(typeof data?.detail === "string" ? data.detail : `Backend request failed (${response.status}).`);
  }
  if (!data || typeof data !== "object") {
    throw new Error("The backend returned an invalid JSON response.");
  }
  return data;
}

const api = {
  getPatients: () => request("/patients"),
  getPatientGaps: (id) => request(`/patients/${encodeURIComponent(id)}/care-gaps`),
  runPatientViewHook: (patientId) => request("/cds-services/care-gaps", {
    method: "POST",
    body: JSON.stringify({
      hook: "patient-view",
      hookInstance: crypto.randomUUID(),
      context: { patientId },
    }),
  }),
};

function App() {
  const [backendPatients, setBackendPatients] = useState([]);
  const [selectedPatientReport, setSelectedPatientReport] = useState(null);
  const [selectedPatientId, setSelectedPatientId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [patientsLoaded, setPatientsLoaded] = useState(false);
  const requestVersion = useRef(0);
  const [apiError, setApiError] = useState("");
  const [copyMessage, setCopyMessage] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [activeNav, setActiveNav] = useState("patients");
  const [cdsCards, setCdsCards] = useState([]);
  const [cdsLoading, setCdsLoading] = useState(false);
  const [cdsError, setCdsError] = useState("");
  // Session-only review panel: manual entries and backend patients added by hand.
  const [panel, setPanel] = useState([]);
  const [prefill, setPrefill] = useState(null);

  useEffect(() => {
    let cancelled = false;

    async function loadPatients() {
      try {
        setLoading(true);
        setApiError("");
        setPatientsLoaded(false);
        const data = await api.getPatients();
        if (!cancelled) {
          if (!Array.isArray(data.patients)) {
            throw new Error("The backend did not return a patient list.");
          }
          setBackendPatients(data.patients);
          setPatientsLoaded(true);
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

  const patientCount = patientsLoaded ? backendPatients.length : "Unavailable";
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
    const version = ++requestVersion.current;
    setCopyMessage("");
    setSelectedPatientId(patientId);
    setActiveNav("briefs");
    setSelectedPatientReport(null);

    setCdsCards([]);
    setCdsError("");
    setCdsLoading(true);

    setLoading(true);
    setApiError("");

    try {
      const [reportResult, cdsResult] = await Promise.allSettled([
        api.getPatientGaps(patientId),
        api.runPatientViewHook(patientId),
      ]);
      if (version !== requestVersion.current) return;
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
      if (version !== requestVersion.current) return;
      setApiError(
        error instanceof Error
          ? error.message
          : "Could not load this patient's care-gap report.",
      );
    } finally {
      if (version === requestVersion.current) {
        setLoading(false);
        setCdsLoading(false);
      }
    }
  }

  async function copyReport() {
    if (!selectedPatientReport) return;

    const text = renderBriefText(entryFromBackendReport(selectedPatientId, selectedPatientReport));

    try {
      await navigator.clipboard.writeText(text);
      setCopyMessage("Report copied.");
    } catch {
      setCopyMessage("Clipboard access is unavailable in this browser.");
    }
    window.setTimeout(() => setCopyMessage(""), 3000);
  }

  function addSelectedToPanel() {
    if (!selectedPatientReport || !selectedPatientId) return;
    setPanel((current) =>
      current.some((entry) => entry.id === selectedPatientId && entry.source === "combined")
        ? current
        : upsertEntry(current, entryFromBackendReport(selectedPatientId, selectedPatientReport)),
    );
    setCopyMessage("Added to the panel below.");
    window.setTimeout(() => setCopyMessage(""), 3000);
  }

  // Opens the intake form for the selected backend patient. Only the ID and the
  // age (from the birth date) are carried over; every other field stays blank.
  function enterMissingFields() {
    if (!selectedPatientReport || !selectedPatientId) return;
    const patient = backendPatients.find((item) => item.patient_id === selectedPatientId);
    setPanel((current) =>
      current.some((entry) => entry.id === selectedPatientId)
        ? current
        : upsertEntry(current, entryFromBackendReport(selectedPatientId, selectedPatientReport)),
    );
    setPrefill({
      form: formForBackendPatient(
        selectedPatientId,
        patient?.birth_date ?? patient?.birthDate,
        selectedPatientReport.as_of,
      ),
    });
  }

  const selectedEntry = selectedPatientReport ? entryFromBackendReport(selectedPatientId, selectedPatientReport) : null;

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
          <button
            className={activeNav === "intake" ? "nav-link active" : "nav-link"}
            onClick={() => navTo("intake")}
          >
            <span className="nav-icon">✎</span> Manual intake
          </button>
          <button
            className={activeNav === "review-panel" ? "nav-link active" : "nav-link"}
            onClick={() => navTo("review-panel")}
          >
            <span className="nav-icon">☰</span> Review panel
            <span className="nav-count">{panel.length}</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="local-badge">
            <span className="local-indicator" />
            {apiError
              ? "BACKEND REQUEST FAILED"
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
                  patientsLoaded && selectedPatientId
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
                  disabled={!patientsLoaded}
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
                      {patientOptionLabel(patient, backendPatients)}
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
                <strong>{patientsLoaded ? totalGapCount : "Unavailable"}</strong>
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
                <strong>{patientsLoaded ? patientsWithGaps : "Unavailable"}</strong>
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
                  <strong>{selectedPatientId ? "Patient report unavailable" : "No patient selected"}</strong>
                  <p>{selectedPatientId ? "Use Retry above to request this patient's report again." : "Select a patient above to load their report."}</p>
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
                      <strong>{patientName(selectedPatientReport.patient, selectedPatientId)}</strong>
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
                <section className="missing-fields" aria-label="Synthetic FHIR review results">
                  <div className="missing-fields-heading"><div>
                    <h3>Synthetic FHIR review results</h3>
                    <p>Same brief format as manual intake. Clinical checks, not official CMS results.</p>
                  </div></div>
                  <div className="brief-findings">
                    {selectedEntry.findings.map((item, index) => (
                      <div className={`finding finding-${item.status === "not_calculable" ? "review" : item.status}`} key={`${item.tag}-${index}`}>
                        <span className={`status-icon status-icon-${item.status === "action" ? "action" : item.status === "ok" ? "ok" : "review"}`} aria-hidden="true">{item.status === "action" ? "!" : item.status === "ok" ? "✓" : "?"}</span>
                        <span className="finding-tag">{item.tag}</span>
                        <div className="finding-copy"><strong>{item.title}</strong>{item.detail && <p>{item.detail}</p>}</div>
                        <span className="finding-status">{item.status.replaceAll("_", " ").toUpperCase()}</span>
                      </div>
                    ))}
                  </div>
                </section>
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
                <section className="missing-fields">
                  <div className="missing-fields-heading">
                    <div>
                      <h3>Pre-visit fields</h3>
                      <p>
                        Structured FHIR facts are shown with their dates and sources.
                        Missing data is unavailable, never estimated.
                      </p>
                    </div>
                    <button
                      className="button button-small"
                      onClick={enterMissingFields}
                      type="button"
                    >
                      Enter these fields
                    </button>
                  </div>
                  <dl className="previsit-fields">
                    {selectedEntry.fields.map((field) => (
                      <div className={field.recorded ? "" : "is-missing"} key={field.label}>
                        <dt>{field.label}</dt>
                        <dd>{field.value}</dd>
                        {field.date && <small>Dated {field.date}</small>}
                        {field.source && <small>Source: {field.source}</small>}
                      </div>
                    ))}
                  </dl>
                </section>
                <footer className="brief-footer">
                  <span>
                    Results are returned by the synthetic-data care-gap
                    backend.
                  </span>
                  <span className="brief-footer-actions">
                    <button
                      className="button button-small"
                      onClick={addSelectedToPanel}
                      type="button"
                    >
                      <span aria-hidden="true">＋</span> Add to panel
                    </button>
                    <button
                      className="button button-small"
                      onClick={copyReport}
                      type="button"
                    >
                      <span>▣</span> Copy report
                    </button>
                  </span>
                </footer>
              </article>
            )}
            <span className="copy-feedback" role="status">
              {copyMessage}
            </span>
          </section>

          <ManualPanel panel={panel} setPanel={setPanel} prefill={prefill} />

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
              Synthetic backend data <i className="footer-green-dot" />
              {apiError ? "Request failed" : loading ? "Loading" : "API connected"}
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
