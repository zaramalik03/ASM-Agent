import { useMemo, useState } from "react";
import "./App.css";

const initialForm = {
  patientId: "",
  age: "",
  medicare: "yes",
  lvef: "",
  hypertension: "yes",
  systolic: "",
  diastolic: "",
  betaBlocker: "on",
  aceArbArni: "on",
  mra: "on",
  sglt2: "on",
  functionalStatus: "yes",
  admissions: "",
  edVisits: "",
  daysSinceDischarge: "",
  followUp: "yes",
  echos: "",
  hrsn: "done",
  primaryCare: "cca",
};

const fieldGroups = [
  {
    title: "Patient",
    fields: [
      { key: "patientId", label: "Patient ID", type: "text", placeholder: "Initials or internal ID", required: true },
      { key: "age", label: "Age", type: "number", min: 18, placeholder: "Years", required: true },
      { key: "medicare", label: "Original Medicare FFS?", type: "select", options: [["yes", "Yes"], ["no", "No"], ["unknown", "Unknown"]] },
      { key: "lvef", label: "LVEF (%)", type: "number", min: 0, max: 100, placeholder: "e.g. 35" },
      { key: "hypertension", label: "Hypertension diagnosis?", type: "select", options: [["yes", "Yes"], ["no", "No"], ["unknown", "Unknown"]] },
      { key: "systolic", label: "Last SBP", type: "number", min: 0, placeholder: "mmHg" },
      { key: "diastolic", label: "Last DBP", type: "number", min: 0, placeholder: "mmHg" },
      { key: "betaBlocker", label: "Evidence-based beta-blocker", type: "select", options: [["on", "On it"], ["not-on", "Not on it"], ["contraindicated", "Contraindicated"], ["unknown", "Unknown"]] },
      { key: "aceArbArni", label: "ACEi / ARB / ARNI", type: "select", options: [["on", "On it"], ["not-on", "Not on it"], ["contraindicated", "Contraindicated"], ["unknown", "Unknown"]] },
      { key: "mra", label: "MRA", type: "select", options: [["on", "On it"], ["not-on", "Not on it"], ["contraindicated", "Contraindicated"], ["unknown", "Unknown"]] },
      { key: "sglt2", label: "SGLT2 inhibitor", type: "select", options: [["on", "On it"], ["not-on", "Not on it"], ["contraindicated", "Contraindicated"], ["unknown", "Unknown"]] },
      { key: "functionalStatus", label: "KCCQ / MLHFQ this calendar year?", type: "select", options: [["yes", "Yes, structured in EHR"], ["no", "No"], ["unknown", "Unknown"]] },
      { key: "admissions", label: "HF admissions, last 12 mo", type: "number", min: 0, placeholder: "0" },
      { key: "edVisits", label: "HF ED visits, last 12 mo", type: "number", min: 0, placeholder: "0" },
      { key: "daysSinceDischarge", label: "Days since last HF discharge", type: "number", min: 0, placeholder: "Blank = none" },
      { key: "followUp", label: "Follow-up within 7 days?", type: "select", options: [["yes", "Yes"], ["no", "No"], ["unknown", "Unknown"]] },
      { key: "echos", label: "Echos, last 12 mo", type: "number", min: 0, placeholder: "0" },
      { key: "hrsn", label: "HRSN screening", type: "select", options: [["done", "Done, no needs"], ["needs", "Done, needs identified"], ["not-done", "Not done"], ["unknown", "Unknown"]] },
      { key: "primaryCare", label: "Primary care link", type: "select", options: [["cca", "CCA signed"], ["established", "PCP established"], ["none", "No link"], ["unknown", "Unknown"]] },
    ],
  },
];

const selectLabel = (key, value) => {
  const field = fieldGroups[0].fields.find((item) => item.key === key);
  return field?.options?.find(([option]) => option === value)?.[1] ?? value;
};

function buildBrief(patient) {
  const findings = [];
  const add = (priority, measure, title, detail) =>
    findings.push({ id: `${measure}-${findings.length}`, priority, measure, title, detail });
  const lvef = Number(patient.lvef);
  const hasLvsd = patient.lvef !== "" && Number.isFinite(lvef) && lvef <= 40;
  const admissions = Number(patient.admissions || 0);
  const edVisits = Number(patient.edVisits || 0);
  const daysSinceDischarge =
    patient.daysSinceDischarge === "" ? null : Number(patient.daysSinceDischarge);

  if (patient.medicare !== "yes") {
    add(
      "review",
      "ELIGIBILITY",
      patient.medicare === "no" ? "Original Medicare FFS not confirmed" : "Medicare FFS status unknown",
      "Confirm model participation eligibility before interpreting these review prompts.",
    );
  }

  if (daysSinceDischarge !== null && daysSinceDischarge <= 30) {
    add(
      "urgent",
      "TRANSITION",
      "Recent HF discharge",
      `${daysSinceDischarge} day${daysSinceDischarge === 1 ? "" : "s"} since discharge. Confirm transition plan and timely follow-up.`,
    );
    if (patient.followUp === "no") {
      add("action", "TRANSITION", "Follow-up not recorded within 7 days", "Review the discharge follow-up plan.");
    }
  }
  if (admissions >= 2 || edVisits >= 3) {
    add(
      "action",
      "UTILIZATION",
      "High recent HF utilization",
      `${admissions} admission${admissions === 1 ? "" : "s"} and ${edVisits} ED visit${edVisits === 1 ? "" : "s"} recorded in the last 12 months. Review care coordination needs.`,
    );
  }

  if (patient.lvef === "" || patient.lvef === "unknown") {
    add("review", "LVSD", "Confirm LVEF eligibility", "Q005/Q008 medication review depends on documented LVSD eligibility.");
  } else if (hasLvsd) {
    add(
      patient.betaBlocker === "not-on" ? "action" : patient.betaBlocker === "on" ? "ok" : "review",
      "Q008",
      patient.betaBlocker === "on" ? "Beta-blocker therapy recorded" : patient.betaBlocker === "not-on" ? "Beta-blocker not recorded" : "Beta-blocker status needs review",
      patient.betaBlocker === "on" ? "Evidence-based beta-blocker marked as present." : patient.betaBlocker === "not-on" ? "Review the treatment plan and any clinical reason for non-use." : "Confirm current therapy and whether a documented reason applies.",
    );
    add(
      patient.aceArbArni === "not-on" ? "action" : patient.aceArbArni === "on" ? "ok" : "review",
      "Q005",
      patient.aceArbArni === "on" ? "ACEi / ARB / ARNI recorded" : patient.aceArbArni === "not-on" ? "ACEi / ARB / ARNI not recorded" : "ACEi / ARB / ARNI status needs review",
      patient.aceArbArni === "on" ? "Therapy marked as present." : patient.aceArbArni === "not-on" ? "Review the treatment plan and any clinical reason for non-use." : "Confirm current therapy and whether a documented reason applies.",
    );
  } else {
    add("ok", "Q005 / Q008", "LVSD threshold not met", `LVEF ${lvef}% is above the ≤40% threshold entered for this prototype review.`);
  }

  if (patient.hypertension === "yes") {
    const systolic = patient.systolic === "" ? null : Number(patient.systolic);
    const diastolic = patient.diastolic === "" ? null : Number(patient.diastolic);
    if (systolic === null || diastolic === null) {
      add("review", "Q236", "Blood pressure missing", "Enter the latest systolic and diastolic readings to review BP control.");
    } else if (systolic >= 140 || diastolic >= 90) {
      add("action", "Q236", "Blood pressure above target", `Latest recorded BP is ${systolic}/${diastolic} mmHg; review the care plan.`);
    } else {
      add("ok", "Q236", "Blood pressure below threshold", `Latest recorded BP is ${systolic}/${diastolic} mmHg.`);
    }
  } else if (patient.hypertension === "unknown") {
    add("review", "Q236", "Hypertension status unknown", "Confirm diagnosis and measure eligibility.");
  }

  add(
    patient.functionalStatus === "yes" ? "ok" : patient.functionalStatus === "no" ? "action" : "review",
    "Q377",
    patient.functionalStatus === "yes" ? "Functional status recorded" : patient.functionalStatus === "no" ? "Functional status assessment not recorded" : "Functional status needs verification",
    patient.functionalStatus === "yes" ? "KCCQ / MLHFQ marked as captured in a structured EHR field this calendar year." : patient.functionalStatus === "no" ? "Check whether a supported functional-status assessment is due." : "Confirm the instrument and assessment date.",
  );

  if (Number(patient.echos || 0) >= 2) {
    add("review", "COST", "Multiple echocardiograms", `${patient.echos} echos recorded in the last 12 months. Confirm repeat imaging has a documented indication.`);
  }
  add(
    patient.hrsn === "done" ? "ok" : patient.hrsn === "needs" ? "action" : "review",
    "IA",
    patient.hrsn === "done" ? "HRSN screening documented" : patient.hrsn === "needs" ? "HRSN needs identified" : "HRSN screening needs review",
    patient.hrsn === "done" ? "Screening marked complete with no needs identified." : patient.hrsn === "needs" ? "Review identified needs and follow-up resources." : "Confirm screening status and document as appropriate.",
  );
  add(
    patient.primaryCare === "cca" || patient.primaryCare === "established" ? "ok" : "action",
    "COLLABORATION",
    patient.primaryCare === "cca" ? "Collaborative care arrangement recorded" : patient.primaryCare === "established" ? "Primary care link recorded" : "Primary care connection needs review",
    patient.primaryCare === "cca" ? "CCA marked signed; consider sending a visit summary to primary care." : patient.primaryCare === "established" ? "PCP marked as established." : "Review care coordination and primary-care connection.",
  );
  add(
    "context",
    "THERAPY CONTEXT",
    "Additional HF therapy snapshot",
    `MRA: ${selectLabel("mra", patient.mra)} · SGLT2 inhibitor: ${selectLabel("sglt2", patient.sglt2)}. Captured for clinician context; not scored by these five measure checks.`,
  );
  return findings;
}

function Field({ field, value, onChange }) {
  const id = `field-${field.key}`;
  return (
    <label className="field" htmlFor={id}>
      <span>{field.label}{field.required && <span className="required-mark"> *</span>}</span>
      {field.type === "select" ? (
        <select id={id} value={value} onChange={(event) => onChange(field.key, event.target.value)}>
          {field.options.map(([option, label]) => (
            <option value={option} key={option}>{label}</option>
          ))}
        </select>
      ) : (
        <input
          id={id}
          type={field.type}
          value={value}
          min={field.min}
          max={field.max}
          placeholder={field.placeholder}
          required={field.required}
          onChange={(event) => onChange(field.key, event.target.value)}
        />
      )}
    </label>
  );
}

function StatusIcon({ priority }) {
  if (priority === "ok") return <span className="status-icon status-icon-ok" aria-hidden="true">✓</span>;
  if (priority === "context") return <span className="status-icon status-icon-context" aria-hidden="true">i</span>;
  if (priority === "urgent") return <span className="status-icon status-icon-urgent" aria-hidden="true">!</span>;
  return <span className={`status-icon status-icon-${priority}`} aria-hidden="true">{priority === "review" ? "?" : "!"}</span>;
}

function App() {
  const [form, setForm] = useState(initialForm);
  const [patients, setPatients] = useState([]);
  const [formError, setFormError] = useState("");
  const [copyMessage, setCopyMessage] = useState("");
  const [activeNav, setActiveNav] = useState("review");

  const openGapCount = useMemo(
    () => patients.reduce((total, patient) => total + patient.findings.filter((finding) => ["urgent", "action", "review"].includes(finding.priority)).length, 0),
    [patients],
  );
  const patientCount = patients.length;

  const updateForm = (key, value) => {
    setForm((current) => ({ ...current, [key]: value }));
    setFormError("");
  };

  const resetForm = () => {
    setForm(initialForm);
    setFormError("");
  };

  const addPatient = (event) => {
    event.preventDefault();
    const patientId = form.patientId.trim();
    const age = Number(form.age);
    if (!patientId || !Number.isInteger(age) || age < 18) {
      setFormError("Enter an internal patient ID and a valid age (18 or older) to create a review.");
      return;
    }
    if (patients.some((patient) => patient.patientId.toLowerCase() === patientId.toLowerCase())) {
      setFormError("That patient ID is already in this panel. Remove the existing entry before adding it again.");
      return;
    }
    setPatients((current) => [
      { ...form, patientId, age, id: `${Date.now()}-${patientId}`, findings: buildBrief(form) },
      ...current,
    ]);
    resetForm();
    setActiveNav("briefs");
  };

  const removePatient = (id) => {
    setPatients((current) => current.filter((patient) => patient.id !== id));
  };

  const patientBrief = (patient) => {
    const lines = [
      `${patient.patientId} | Age ${patient.age} | ${patient.findings.filter((finding) => ["urgent", "action", "review"].includes(finding.priority)).length} items to review`,
      ...patient.findings.map((finding) => `${finding.priority.toUpperCase()}  ${finding.measure}: ${finding.title}. ${finding.detail}`),
    ];
    return lines.join("\n");
  };

  const copyText = async (text, successMessage) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopyMessage(successMessage);
    } catch {
      setCopyMessage("Clipboard access is unavailable in this browser.");
    }
    window.setTimeout(() => setCopyMessage(""), 3000);
  };

  const navTo = (id) => {
    setActiveNav(id);
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top" onClick={() => setActiveNav("review")} aria-label="ASM HF home">
          <span className="brand-mark">A</span>
          <span className="brand-copy"><strong>ASM<span className="brand-dot">.</span>HF</strong><small>PRE-VISIT REVIEW</small></span>
        </a>
        <div className="sidebar-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          <button className={activeNav === "review" ? "nav-link active" : "nav-link"} onClick={() => navTo("review")}><span className="nav-icon">＋</span> New review</button>
          <button className={activeNav === "panel" ? "nav-link active" : "nav-link"} onClick={() => navTo("panel")}><span className="nav-icon">▦</span> Patient panel <span className="nav-count">{patientCount}</span></button>
          <button className={activeNav === "briefs" ? "nav-link active" : "nav-link"} onClick={() => navTo("briefs")}><span className="nav-icon">≡</span> Physician briefs</button>
        </nav>
        <div className="sidebar-bottom">
          <div className="local-badge"><span className="local-indicator" />LOCAL SESSION</div>
          <p>Entries stay in this browser tab and clear when you close or refresh it.</p>
        </div>
      </aside>

      <main className="main-content" id="top">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><span className="breadcrumb-divider">/</span><strong>Pre-visit review</strong></div>
          <div className="topbar-right"><span className="date-chip">ASM launch <b>Jan 1, 2027</b></span><span className="avatar">HF</span></div>
        </header>

        <div className="content-wrap">
          <section className="hero">
            <div className="hero-copy">
              <div className="eyebrow"><span className="eyebrow-dot" /> HEART FAILURE CARE WORKSPACE</div>
              <h1>Pre-visit review</h1>
              <p>Turn key patient signals into a focused, prioritized brief for the next visit.</p>
            </div>
            <div className="hero-aside"><span className="hero-aside-icon">✳</span><span>Care team<br /><strong>Review workspace</strong></span></div>
          </section>

          <div className="privacy-callout">
            <span className="privacy-icon" aria-hidden="true">◇</span>
            <div><strong>Privacy-first by design</strong><p>Runs entirely in your browser. Nothing is sent to a server or saved to storage. Use initials or an internal ID only — never names or MRNs.</p></div>
          </div>
          <div className="caution-callout"><span className="caution-mark">!</span><p>Decision support prototype only. Rules reflect the final rule plus CY2027 proposed changes (not yet final). Verify current measure specifications; this is not clinical or financial advice.</p></div>

          <section className="section-block" id="review">
            <div className="section-heading">
              <div><div className="section-kicker">PATIENT INTAKE</div><h2>Start a review</h2><p>Enter the latest available information. Unknown values are okay.</p></div>
              <span className="step-pill"><span>01</span> PATIENT DETAILS</span>
            </div>
            <form className="patient-form" onSubmit={addPatient}>
              {fieldGroups.map((group) => (
                <div className="form-group" key={group.title}>
                  <div className="form-group-heading"><span className="form-group-icon">✳</span><h3>{group.title}</h3><span className="form-group-caption">Use de-identified information</span></div>
                  <div className="form-grid">
                    {group.fields.map((field) => <Field key={field.key} field={field} value={form[field.key]} onChange={updateForm} />)}
                  </div>
                </div>
              ))}
              {formError && <p className="form-error" role="alert">{formError}</p>}
              <div className="form-actions">
                <p><span className="required-mark">*</span> Required to create a review</p>
                <div className="action-buttons">
                  <button className="button button-quiet" type="button" onClick={resetForm}>Clear form</button>
                  <button className="button button-primary" type="submit">Review &amp; add to panel <span aria-hidden="true">→</span></button>
                </div>
              </div>
            </form>
          </section>

          <section className="section-block panel-section" id="panel">
            <div className="section-heading">
              <div><div className="section-kicker">AT A GLANCE</div><h2>Panel summary <span className="heading-count">{patientCount}</span></h2><p>Prioritized follow-ups across your reviewed patients.</p></div>
            </div>
            <div className="summary-grid">
              <article className="summary-card summary-card-open"><div className="summary-card-top"><span className="summary-icon">!</span><span>ITEMS TO REVIEW</span></div><strong>{openGapCount}</strong><small>Across {patientCount} {patientCount === 1 ? "patient" : "patients"}</small></article>
              <article className="summary-card"><div className="summary-card-top"><span className="summary-icon summary-icon-blue">▦</span><span>PATIENTS</span></div><strong>{patientCount}</strong><small>In this browser session</small></article>
              <article className="summary-card summary-card-green"><div className="summary-card-top"><span className="summary-icon summary-icon-green">✓</span><span>NO OPEN ITEMS</span></div><strong>{Math.max(patientCount - patients.filter((patient) => patient.findings.some((finding) => ["urgent", "action", "review"].includes(finding.priority))).length, 0)}</strong><small>Patients with no review prompts</small></article>
            </div>
            <div className="panel-table-wrap">
              <div className="panel-table-head"><span>REVIEW ITEMS</span><span>PATIENTS</span><span>PRIORITY</span></div>
              {patients.length === 0 ? (
                <div className="empty-panel"><div className="empty-icon">✳</div><strong>Your panel is ready</strong><span>Add a de-identified patient review to see prioritized items here.</span></div>
              ) : (
                <div className="panel-rows">
                  {patients.map((patient) => {
                    const reviewFindings = patient.findings.filter((finding) => ["urgent", "action", "review"].includes(finding.priority));
                    const topPriority = reviewFindings.some((finding) => finding.priority === "urgent") ? "urgent" : reviewFindings.some((finding) => finding.priority === "action") ? "action" : reviewFindings.length ? "review" : "ok";
                    return (
                      <button key={patient.id} className="panel-row" onClick={() => navTo("briefs")} type="button">
                        <span className="panel-row-name"><span className={`row-priority-dot ${topPriority}`} /><strong>{reviewFindings.length ? `${reviewFindings.length} item${reviewFindings.length === 1 ? "" : "s"} to review` : "No open items"}</strong><small>Age {patient.age} · LVEF {patient.lvef === "" ? "not entered" : `${patient.lvef}%`}</small></span>
                        <span className="patient-id-cell">{patient.patientId}</span>
                        <span className={`priority-pill ${topPriority}`}>{topPriority === "ok" ? "CLEAR" : topPriority.toUpperCase()}</span>
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="panel-footer">
                <span className="copy-feedback" role="status">{copyMessage}</span>
                <button className="button button-outline" disabled={!patients.length} onClick={() => copyText(patients.map(patientBrief).join("\n\n--------------------\n\n"), "All briefs copied.")} type="button"><span>▣</span> Copy all briefs</button>
              </div>
            </div>
          </section>

          <section className="section-block briefs-section" id="briefs">
            <div className="section-heading">
              <div><div className="section-kicker">READY FOR THE CARE TEAM</div><h2>Physician briefs</h2><p>Quick review prompts, ordered by urgency.</p></div>
              {patients.length > 0 && <span className="step-pill"><span>{patientCount.toString().padStart(2, "0")}</span> {patientCount === 1 ? "BRIEF" : "BRIEFS"}</span>}
            </div>
            {patients.length === 0 ? (
              <div className="empty-briefs"><span className="empty-brief-icon">≡</span><div><strong>No briefs yet</strong><p>Add a patient review to generate a prioritized care-team brief.</p></div></div>
            ) : (
              <div className="brief-list">
                {patients.map((patient) => {
                  const priorityOrder = ["urgent", "action", "review", "ok", "context"];
                  const sortedFindings = [...patient.findings].sort((a, b) => priorityOrder.indexOf(a.priority) - priorityOrder.indexOf(b.priority));
                  return (
                    <article className="brief-card" key={patient.id}>
                      <header className="brief-header">
                        <div className="brief-patient"><span className="patient-avatar">{patient.patientId.slice(0, 2).toUpperCase()}</span><div><strong>{patient.patientId}</strong><span>Age {patient.age} <i /> Original Medicare FFS: {selectLabel("medicare", patient.medicare)}</span></div></div>
                        <div className="brief-header-actions"><span className={`brief-gap-count ${sortedFindings.some((finding) => ["urgent", "action", "review"].includes(finding.priority)) ? "has-gaps" : ""}`}>{patient.findings.filter((finding) => ["urgent", "action", "review"].includes(finding.priority)).length} TO REVIEW</span><button className="icon-button" aria-label={`Remove ${patient.patientId}`} title="Remove from panel" onClick={() => removePatient(patient.id)} type="button">×</button></div>
                      </header>
                      <div className="brief-findings">
                        {sortedFindings.map((finding) => (
                          <div className={`finding finding-${finding.priority}`} key={finding.id}>
                            <StatusIcon priority={finding.priority} />
                            <span className="finding-tag">{finding.measure}</span>
                            <div className="finding-copy"><strong>{finding.title}</strong><p>{finding.detail}</p></div>
                            <span className="finding-status">{finding.priority === "ok" ? "DOCUMENTED" : finding.priority === "context" ? "CONTEXT" : finding.priority === "urgent" ? "PRIORITY" : finding.priority === "review" ? "VERIFY" : "ACTION"}</span>
                          </div>
                        ))}
                      </div>
                      <footer className="brief-footer">
                        <span>Generated from manually entered, unverified data.</span>
                        <button className="button button-small" onClick={() => copyText(patientBrief(patient), `Brief for ${patient.patientId} copied.`)} type="button"><span>▣</span> Copy brief</button>
                      </footer>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          <section className="facts-card">
            <div className="facts-heading"><span className="facts-icon">i</span><div><strong>Model facts &amp; limitations</strong><p>Keep this prototype in context</p></div></div>
            <div className="facts-content">
              <p><strong>Quality measures:</strong> Q492 (claims-based, risk-standardized cardiovascular admissions), Q008 (beta-blocker for LVSD), Q005 (ACEi / ARB / ARNI for LVSD), Q236 (blood pressure control), and Q377 (functional status; eCQM with supported instruments such as KCCQ / MLHFQ).</p>
              <p><strong>Other model areas:</strong> Improvement activities include HRSN screening and primary-care connection; collaborative care includes a care arrangement. Episode-based cost is calculated by CMS from claims and is not estimated here.</p>
              <p><strong>Reference framing from the supplied brief:</strong> quality 50% / cost 50%. This prototype does not calculate either score. Q492 and episode-based cost depend on CMS claims-based methods.</p>
              <p><strong>Important:</strong> Values entered here do not calculate official CMS performance. Eligibility, exclusions, reporting periods, value sets, claims attribution, and proposed CY2027 changes require independent verification.</p>
            </div>
          </section>
          <footer className="page-footer"><span>ASM.HF <i /> Pre-visit review prototype</span><span>Local session only <i className="footer-green-dot" /> No backend connection</span></footer>
        </div>
      </main>
    </div>
  );
}

export default App;
