// Add manual patient intake, clear form, panel management, and individual and combined brief copying
import { useEffect, useState } from "react";
import {
  EMPTY_FORM,
  STATUS_LABELS,
  combineWithBackend,
  priorityOf,
  renderAllBriefsText,
  renderBriefText,
  reviewPatient,
  sourceLabel,
  sortPanel,
  upsertEntry,
  validateForm,
} from "./previsitReview.js";

const NOT_RECORDED = { value: "", label: "Not recorded" };
const YES_NO = [NOT_RECORDED, { value: "yes", label: "Yes" }, { value: "no", label: "No" }];
const THERAPY = [
  NOT_RECORDED,
  { value: "on", label: "On it" },
  { value: "off", label: "Not on it" },
  { value: "exception", label: "Documented reason not to" },
];

const GROUPS = [
  {
    title: "Patient",
    caption: "Use initials or an internal ID",
    fields: [
      { key: "patientId", label: "Patient ID", type: "text", required: true, placeholder: "e.g. ZM-014", maxLength: 64 },
      { key: "age", label: "Age", type: "number" },
      { key: "medicareFfs", label: "Original Medicare FFS?", options: YES_NO },
      { key: "lvef", label: "LVEF %", type: "number" },
    ],
  },
  {
    title: "Blood pressure and therapy",
    caption: "Q236, Q008, Q005",
    fields: [
      { key: "hypertension", label: "Hypertension dx?", options: YES_NO },
      { key: "sbp", label: "Last SBP", type: "number" },
      { key: "dbp", label: "Last DBP", type: "number" },
      { key: "betaBlocker", label: "Evidence-based beta-blocker", options: THERAPY },
      { key: "raas", label: "ACEi / ARB / ARNI", options: THERAPY },
      { key: "mra", label: "MRA", options: THERAPY },
      { key: "sglt2", label: "SGLT2 inhibitor", options: THERAPY },
      {
        key: "functionalStatus",
        label: "KCCQ/MLHFQ this calendar year?",
        options: [
          NOT_RECORDED,
          { value: "structured", label: "Yes, in EHR structured field" },
          { value: "unstructured", label: "Yes, paper / scanned / free text" },
          { value: "no", label: "No" },
        ],
      },
    ],
  },
  {
    title: "Utilization and care links",
    caption: "Q492 and cost drivers, improvement activities",
    fields: [
      { key: "hfAdmissions", label: "HF admissions, last 12 mo", type: "number" },
      { key: "hfEdVisits", label: "HF ED visits, last 12 mo", type: "number" },
      { key: "daysSinceDischarge", label: "Days since last HF discharge (blank = none)", type: "number" },
      { key: "followUp7", label: "Follow-up within 7 days of discharge?", options: YES_NO },
      { key: "echos", label: "Echos, last 12 mo", type: "number" },
      {
        key: "hrsn",
        label: "HRSN screening",
        options: [
          NOT_RECORDED,
          { value: "done_none", label: "Done, no needs" },
          { value: "done_needs", label: "Done, needs identified" },
          { value: "not_done", label: "Not done" },
        ],
      },
      {
        key: "pcpLink",
        label: "Primary care link",
        options: [
          NOT_RECORDED,
          { value: "cca", label: "CCA signed" },
          { value: "pcp_no_cca", label: "PCP identified, no CCA" },
          { value: "none", label: "No PCP identified" },
        ],
      },
    ],
  },
];

const STATUS_ICONS = {
  action: { className: "status-icon-action", symbol: "!" },
  not_calculable: { className: "status-icon-review", symbol: "?" },
  ok: { className: "status-icon-ok", symbol: "✓" },
  not_applicable: { className: "status-icon-context", symbol: "–" },
  note: { className: "status-icon-context", symbol: "i" },
};

const briefAnchor = (id) => `brief-${id}`;

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * Manual intake form, panel summary and physician briefs.
 * The panel lives in the parent so backend patients can be added to it too.
 * Nothing here is sent to a server or saved; a page reload clears it.
 */
export default function ManualPanel({ panel, setPanel, prefill }) {
  const [form, setForm] = useState(EMPTY_FORM);

  // "Enter missing fields" on a backend patient sends a pre-filled form here.
  useEffect(() => {
    if (!prefill) return;
    setForm(prefill.form);
    setErrors([]);
    document.getElementById("intake")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [prefill]);
  const [errors, setErrors] = useState([]);
  const [message, setMessage] = useState("");

  const sorted = sortPanel(panel);
  const openGaps = panel.reduce((total, entry) => total + entry.gapCount, 0);
  const withoutGaps = panel.filter((entry) => entry.gapCount === 0).length;

  function flash(text) {
    setMessage(text);
    window.setTimeout(() => setMessage((current) => (current === text ? "" : current)), 3000);
  }

  function update(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
    setErrors([]);
  }

  function submit(event) {
    event.preventDefault();
    const problems = validateForm(form);
    setErrors(problems);
    if (problems.length > 0) return;
    const reviewed = reviewPatient(form);
    const existing = panel.find((item) => item.id === reviewed.id);
    const replaced = Boolean(existing);
    // A backend patient keeps the gaps the backend reported; the entered fields are added to them.
    const entry = existing && existing.source !== "manual" ? combineWithBackend(reviewed, existing) : reviewed;
    setPanel((current) => upsertEntry(current, entry));
    setForm(EMPTY_FORM);
    flash(replaced ? `Patient ${entry.id} updated in the panel.` : `Patient ${entry.id} added to the panel.`);
    window.setTimeout(() => {
      document.getElementById("review-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 0);
  }

  function clearForm() {
    setForm(EMPTY_FORM);
    setErrors([]);
  }

  async function copyOne(entry) {
    const ok = await copyText(renderBriefText(entry));
    flash(ok ? `Brief for ${entry.id} copied.` : "Clipboard access is unavailable in this browser.");
  }

  async function copyAll() {
    const ok = await copyText(renderAllBriefsText(panel));
    flash(ok ? `${panel.length} ${panel.length === 1 ? "brief" : "briefs"} copied.` : "Clipboard access is unavailable in this browser.");
  }

  function remove(id) {
    setPanel((current) => current.filter((entry) => entry.id !== id));
  }

  return (
    <>
      <section className="section-block" id="intake">
        <div className="section-heading">
          <div>
            <div className="section-kicker">MANUAL INTAKE</div>
            <h2>Review a patient by hand</h2>
            <p>
              Entered values stay in this browser tab: they are not sent to the
              backend or saved, and a page reload clears them.
            </p>
          </div>
        </div>

        <form className="patient-form" onSubmit={submit} noValidate>
          {GROUPS.map((group) => (
            <div className="form-group" key={group.title}>
              <div className="form-group-heading">
                <span className="form-group-icon" aria-hidden="true">◆</span>
                <h3>{group.title}</h3>
                <span className="form-group-caption">{group.caption}</span>
              </div>
              <div className="form-grid">
                {group.fields.map((field) => (
                  <label className="field" key={field.key}>
                    <span>
                      {field.label}
                      {field.required && <span className="required-mark"> *</span>}
                    </span>
                    {field.options ? (
                      <select value={form[field.key]} onChange={(event) => update(field.key, event.target.value)}>
                        {field.options.map((option) => (
                          <option key={option.value} value={option.value}>{option.label}</option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type={field.type}
                        inputMode={field.type === "number" ? "numeric" : undefined}
                        min={field.type === "number" ? 0 : undefined}
                        maxLength={field.maxLength}
                        autoComplete="off"
                        placeholder={field.placeholder}
                        value={form[field.key]}
                        onChange={(event) => update(field.key, event.target.value)}
                      />
                    )}
                  </label>
                ))}
              </div>
            </div>
          ))}

          {errors.length > 0 && (
            <div className="form-error" role="alert">
              {errors.map((error) => (
                <div key={error}>{error}</div>
              ))}
            </div>
          )}

          <div className="form-actions">
            <p>Anything left as “Not recorded” or blank is reported as not calculable, never assumed.</p>
            <div className="action-buttons">
              <button className="button button-quiet" type="button" onClick={clearForm}>
                Clear form
              </button>
              <button className="button button-primary" type="submit">
                Review &amp; add to panel
              </button>
            </div>
          </div>
        </form>
      </section>

      <section className="section-block panel-section" id="review-panel">
        <div className="section-heading">
          <div>
            <div className="section-kicker">THIS SESSION</div>
            <h2>
              Panel summary <span className="heading-count">{panel.length}</span>
            </h2>
            <p>Patients reviewed in this tab, most open gaps first.</p>
          </div>
        </div>

        <div className="summary-grid">
          <article className="summary-card summary-card-open">
            <div className="summary-card-top">
              <span className="summary-icon">!</span>
              <span>OPEN GAPS</span>
            </div>
            <strong>{openGaps}</strong>
            <small>Action lines across the panel</small>
          </article>
          <article className="summary-card">
            <div className="summary-card-top">
              <span className="summary-icon summary-icon-blue">▦</span>
              <span>PATIENTS</span>
            </div>
            <strong>{panel.length}</strong>
            <small>In this panel</small>
          </article>
          <article className="summary-card summary-card-green">
            <div className="summary-card-top">
              <span className="summary-icon summary-icon-green">✓</span>
              <span>NO OPEN GAPS</span>
            </div>
            <strong>{withoutGaps}</strong>
            <small>May still have missing data</small>
          </article>
        </div>

        <div className="panel-table-wrap">
          {panel.length === 0 ? (
            <div className="empty-panel">
              <span className="empty-icon" aria-hidden="true">◫</span>
              <strong>No patients in the panel yet</strong>
              <span>Use “Review &amp; add to panel” above, or add a backend patient from their report.</span>
            </div>
          ) : (
            <>
              <div className="panel-table-head">
                <span>PATIENT</span>
                <span>OPEN GAPS</span>
                <span>STATUS</span>
              </div>
              <div className="panel-rows">
                {sorted.map((entry) => {
                  const priority = priorityOf(entry);
                  return (
                    <button
                      className="panel-row"
                      key={entry.id}
                      type="button"
                      onClick={() =>
                        document.getElementById(briefAnchor(entry.id))?.scrollIntoView({ behavior: "smooth", block: "start" })
                      }
                    >
                      <span className="panel-row-name">
                        <span className={`row-priority-dot ${priority.key}`} />
                        <strong>{entry.name || entry.id}</strong>
                        <small>{sourceLabel(entry)}</small>
                      </span>
                      <span className="patient-id-cell">
                        {entry.gapCount} open
                        {entry.dataNeededCount > 0 && ` · ${entry.dataNeededCount} not calculable`}
                      </span>
                      <span className={`priority-pill ${priority.key}`}>{priority.label}</span>
                    </button>
                  );
                })}
              </div>
            </>
          )}
          <div className="panel-footer">
            <span className="copy-feedback" role="status">{message}</span>
            <button
              className="button button-outline panel-copy-all"
              type="button"
              disabled={panel.length === 0}
              onClick={copyAll}
            >
              <span aria-hidden="true">▣</span> Copy all briefs
            </button>
          </div>
        </div>
      </section>

      <section className="section-block briefs-section" id="physician-briefs">
        <div className="section-heading">
          <div>
            <div className="section-kicker">PRIORITIZED</div>
            <h2>Physician briefs</h2>
            <p>Action lines first, then missing data, then what is in place.</p>
          </div>
        </div>

        {panel.length === 0 ? (
          <div className="empty-briefs">
            <span className="empty-brief-icon" aria-hidden="true">≡</span>
            <div>
              <strong>No briefs yet</strong>
              <p>Each patient added to the panel gets a brief here.</p>
            </div>
          </div>
        ) : (
          <div className="brief-list">
            {sorted.map((entry) => (
              <article className="brief-card" key={entry.id} id={briefAnchor(entry.id)}>
                <header className="brief-header">
                  <div className="brief-patient">
                    <span className="patient-avatar">{entry.id.slice(0, 2).toUpperCase()}</span>
                    <div>
                      <strong>{entry.name || entry.id}</strong>
                      <span>{sourceLabel(entry)}{entry.name && ` · ID ${entry.id}`}</span>
                    </div>
                  </div>
                  <div className="brief-header-actions">
                    <span className={`brief-gap-count ${entry.gapCount > 0 ? "has-gaps" : ""}`}>
                      {entry.gapCount} {entry.gapCount === 1 ? "GAP" : "GAPS"}
                    </span>
                    <button
                      className="icon-button"
                      type="button"
                      aria-label={`Remove ${entry.id} from panel`}
                      onClick={() => remove(entry.id)}
                    >
                      ×
                    </button>
                  </div>
                </header>
                <div className="brief-findings">
                  {entry.findings.map((item, index) => {
                    const icon = STATUS_ICONS[item.status];
                    return (
                      <div className={`finding finding-${item.status === "not_calculable" ? "review" : item.status}`} key={`${item.tag}-${index}`}>
                        <span className={`status-icon ${icon.className}`} aria-hidden="true">{icon.symbol}</span>
                        <span className="finding-tag">{item.tag.toUpperCase()}</span>
                        <div className="finding-copy">
                          <strong>{item.title}</strong>
                          {item.detail && <p>{item.detail}</p>}
                        </div>
                        <span className="finding-status">{STATUS_LABELS[item.status]}</span>
                      </div>
                    );
                  })}
                </div>
                {entry.fields?.length > 0 && (
                  <dl className="previsit-fields" aria-label={`Pre-visit fields for ${entry.id}`}>
                    {entry.fields.map((field) => (
                      <div className={field.recorded ? "" : "is-missing"} key={field.label}>
                        <dt>{field.label}</dt>
                        <dd>{field.value}</dd>
                        {field.date && <small>Dated {field.date}</small>}
                        {field.source && <small>Source: {field.source}</small>}
                      </div>
                    ))}
                  </dl>
                )}
                <footer className="brief-footer">
                  <span>Decision support only. Requires clinician review. Not an official CMS result.</span>
                  <button className="button button-small" type="button" onClick={() => copyOne(entry)}>
                    <span aria-hidden="true">▣</span> Copy
                  </button>
                </footer>
              </article>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
