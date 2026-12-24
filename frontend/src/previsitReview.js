// Add manual review rules, synthetic patient labels, backend-result merging, and brief formatting
// Pre-visit review rules for manually entered patients.
// Pure functions: nothing here calls the backend or stores anything.
// Decision support only. A blank answer is never treated as "yes" or "no";
// it produces a "not calculable" line instead.

export const EMPTY_FORM = {
  patientId: "",
  age: "",
  medicareFfs: "",
  lvef: "",
  hypertension: "",
  sbp: "",
  dbp: "",
  betaBlocker: "",
  raas: "",
  mra: "",
  sglt2: "",
  functionalStatus: "",
  hfAdmissions: "",
  hfEdVisits: "",
  daysSinceDischarge: "",
  followUp7: "",
  echos: "",
  hrsn: "",
  pcpLink: "",
};

export const STATUS_LABELS = {
  action: "ACTION",
  not_calculable: "NOT CALCULABLE",
  ok: "OK",
  not_applicable: "NOT APPLICABLE",
  note: "NOTE",
};

const STATUS_ORDER = ["action", "not_calculable", "ok", "not_applicable", "note"];

const NUMBER_FIELDS = {
  age: { label: "Age", min: 0, max: 120 },
  lvef: { label: "LVEF %", min: 1, max: 90 },
  sbp: { label: "Last SBP", min: 40, max: 300 },
  dbp: { label: "Last DBP", min: 20, max: 200 },
  hfAdmissions: { label: "HF admissions", min: 0, max: 99 },
  hfEdVisits: { label: "HF ED visits", min: 0, max: 99 },
  daysSinceDischarge: { label: "Days since last HF discharge", min: 0, max: 3650 },
  echos: { label: "Echos", min: 0, max: 99 },
};

const ID_PATTERN = /^[A-Za-z0-9._-]{1,64}$/;

function toNumber(value) {
  const text = String(value ?? "").trim();
  return text === "" ? null : Number(text);
}

/** Returns a list of plain-language problems; an empty list means the form can be reviewed. */
export function validateForm(form) {
  const errors = [];
  const id = String(form.patientId ?? "").trim();
  if (!id) {
    errors.push("Enter a patient ID (initials or an internal ID).");
  } else if (!ID_PATTERN.test(id)) {
    errors.push(
      "Patient ID can use up to 64 letters, numbers, dots, dashes or underscores, with no spaces. Use initials, an internal ID or the backend patient ID, not a name or MRN.",
    );
  }
  for (const [key, rule] of Object.entries(NUMBER_FIELDS)) {
    const text = String(form[key] ?? "").trim();
    if (text === "") continue;
    const value = Number(text);
    if (!Number.isInteger(value) || value < rule.min || value > rule.max) {
      errors.push(`${rule.label} must be a whole number from ${rule.min} to ${rule.max}, or left blank.`);
    }
  }
  return errors;
}

const DRIVER_NOTE = "Driver flag only. CMS computes this from claims; no score is estimated here.";

function medicationFinding(tag, drugLabel, answer, lvef) {
  if (lvef === null) {
    return { tag, status: "not_calculable", title: `${drugLabel}: LVEF not recorded.`, detail: "The measure applies to LVEF of 40% or lower, so it cannot be assessed without an LVEF." };
  }
  if (lvef > 40) {
    return { tag, status: "not_applicable", title: `LVEF ${lvef}% is above 40%.`, detail: "If any prior LVEF was 40% or lower, the measure still applies. Check the record." };
  }
  if (answer === "on") {
    return { tag, status: "ok", title: `${drugLabel} therapy present.`, detail: `LVEF ${lvef}%.` };
  }
  if (answer === "exception") {
    return { tag, status: "ok", title: `${drugLabel}: documented reason for not prescribing.`, detail: "Confirm the reason is recorded where the measure can read it." };
  }
  if (answer === "off") {
    return { tag, status: "action", title: `${drugLabel} not recorded with LVEF ${lvef}%.`, detail: "Prescribe if appropriate, or document the medical or patient reason." };
  }
  return { tag, status: "not_calculable", title: `${drugLabel} status not recorded.`, detail: `LVEF ${lvef}% puts this patient in the measure; record whether therapy is in place.` };
}

/** Reviews one manually entered patient. Call validateForm first. */
export function reviewPatient(form) {
  const id = String(form.patientId).trim();
  const age = toNumber(form.age);
  const lvef = toNumber(form.lvef);
  const sbp = toNumber(form.sbp);
  const dbp = toNumber(form.dbp);
  const admissions = toNumber(form.hfAdmissions);
  const edVisits = toNumber(form.hfEdVisits);
  const days = toNumber(form.daysSinceDischarge);
  const echos = toNumber(form.echos);
  const findings = [];
  const add = (tag, status, title, detail = "") => findings.push({ tag, status, title, detail });

  // Scope
  if (form.medicareFfs === "no") {
    add("ASM scope", "note", "Not Original Medicare fee-for-service.", "Outside ASM measurement. The lines below are clinical reminders only.");
  } else if (form.medicareFfs !== "yes") {
    add("ASM scope", "not_calculable", "Original Medicare fee-for-service status not recorded.", "ASM applies to Original Medicare beneficiaries; confirm coverage.");
  }

  // Q492 drivers: transition after discharge
  if (days !== null && days <= 30) {
    add("Q492 / transition", "action", `Recent discharge (${days} d ago).`, `Keep on the 30-day high-risk list: weight and symptom call, diuretic plan. ${DRIVER_NOTE}`);
  }
  if (days !== null) {
    if (form.followUp7 === "yes") {
      add("Q492 / transition", "ok", "Follow-up within 7 days of discharge documented.");
    } else if (form.followUp7 === "no") {
      if (days <= 7) {
        add("Q492 / transition", "action", `No follow-up visit yet; ${7 - days} d left in the 7-day window.`, "Book the post-discharge visit now.");
      } else if (days <= 30) {
        add("Q492 / transition", "action", "No follow-up within 7 days of discharge.", "Arrange contact as soon as possible while the patient is in the 30-day window.");
      } else {
        add("Q492 / transition", "note", "No follow-up within 7 days was documented after the last discharge.", "The window has passed; noted for context.");
      }
    } else if (days <= 30) {
      add("Q492 / transition", "not_calculable", "Follow-up within 7 days of discharge not recorded.");
    }
  }

  // Q492 drivers: utilization
  if (admissions === null && edVisits === null) {
    add("Q492", "not_calculable", "HF admissions and ED visits in the last 12 months not recorded.");
  } else if ((admissions ?? 0) >= 2 || (edVisits ?? 0) >= 2) {
    const parts = [];
    if (admissions !== null) parts.push(`${admissions} ${admissions === 1 ? "admission" : "admissions"}`);
    if (edVisits !== null) parts.push(`${edVisits} ED ${edVisits === 1 ? "visit" : "visits"}`);
    add("Q492", "action", `High utilizer (${parts.join(", ")} in 12 months).`, `Consider a diuretic action plan, nurse calls, remote monitoring and a primary-care touchpoint. ${DRIVER_NOTE}`);
  } else {
    add("Q492", "ok", "No repeated HF admissions or ED visits recorded in 12 months.", DRIVER_NOTE);
  }

  // Cost driver
  if (echos === null) {
    add("Cost (EBCM)", "not_calculable", "Echo count for the last 12 months not recorded.");
  } else if (echos >= 2) {
    add("Cost (EBCM)", "action", `${echos} echos in 12 months.`, `Repeat imaging should rest on a documented change in status or therapy; record the indication. ${DRIVER_NOTE}`);
  } else {
    add("Cost (EBCM)", "ok", "No repeat-echo flag.", DRIVER_NOTE);
  }

  // Q008 and Q005
  findings.push(medicationFinding("Q008", "Evidence-based beta-blocker", form.betaBlocker, lvef));
  findings.push(medicationFinding("Q005", "ACEi / ARB / ARNI", form.raas, lvef));

  // Other guideline therapy (not ASM measures)
  if (lvef !== null && lvef <= 40) {
    for (const [answer, label] of [[form.mra, "MRA"], [form.sglt2, "SGLT2 inhibitor"]]) {
      if (answer === "off") {
        add("Therapy review", "action", `${label} not recorded with LVEF ${lvef}%.`, "Not an ASM measure. Review whether it is appropriate, or document why not.");
      } else if (answer === "on") {
        add("Therapy review", "ok", `${label} present.`, "Not an ASM measure.");
      } else if (answer === "exception") {
        add("Therapy review", "ok", `${label}: documented reason for not prescribing.`, "Not an ASM measure.");
      }
    }
  }

  // Q236 blood pressure control (hypertension measure, ages 18-85)
  const bpText = sbp !== null && dbp !== null ? `${sbp}/${dbp}` : null;
  const bpHigh = (sbp !== null && sbp >= 140) || (dbp !== null && dbp >= 90);
  if (form.hypertension === "yes") {
    if (age === null) {
      add("Q236", "not_calculable", "Age not recorded.", "Q236 covers ages 18 to 85 with a hypertension diagnosis.");
    } else if (age < 18 || age > 85) {
      add("Q236", "not_applicable", `Age ${age} is outside the 18 to 85 range for Q236.`);
    } else if (bpText === null) {
      add("Q236", "action", "No complete blood pressure reading recorded.", "A missing reading counts as not controlled. Record systolic and diastolic values.");
    } else if (bpHigh) {
      add("Q236", "action", `BP ${bpText} is not controlled (target below 140/90).`, "The most recent reading in the period is the one that counts.");
    } else {
      add("Q236", "ok", `BP ${bpText} controlled.`);
    }
  } else if (form.hypertension === "no") {
    add("Q236", "not_applicable", "No hypertension diagnosis.", "Q236 applies only to patients with hypertension.");
    if (bpHigh) {
      add("BP reminder", "action", `Last BP ${bpText ?? `${sbp ?? "?"}/${dbp ?? "?"}`} is at or above 140/90.`, "Monitoring reminder, not a Q236 result. Recheck and review for hypertension.");
    }
  } else {
    add("Q236", "not_calculable", "Hypertension diagnosis not recorded.");
  }

  // Q377 functional status (eCQM only, no fallback)
  if (form.functionalStatus === "structured") {
    add("Q377", "ok", "KCCQ or MLHFQ captured in a structured EHR field this year.", "The measure also needs a follow-up assessment 30 to 180 days after the first one.");
  } else if (form.functionalStatus === "unstructured") {
    add("Q377", "action", "KCCQ or MLHFQ done, but not in a structured EHR field.", "Q377 is eCQM-only with no fallback: paper, scanned or free-text results do not count. Enter the score in the structured field.");
  } else if (form.functionalStatus === "no") {
    add("Q377", "action", "No KCCQ or MLHFQ this calendar year.", "Administer one and record it in the structured field; repeat 30 to 180 days later.");
  } else {
    add("Q377", "not_calculable", "Functional status assessment not recorded.");
  }

  // Improvement activity: HRSN screening
  if (form.hrsn === "done_none") {
    add("Improvement activity", "ok", "HRSN screening documented; no needs identified.");
  } else if (form.hrsn === "done_needs") {
    add("Improvement activity", "action", "HRSN screening found needs.", "Refer to community resources and share with primary care.");
  } else if (form.hrsn === "not_done") {
    add("Improvement activity", "action", "HRSN screening not done.", "Screen at this visit and document the result.");
  } else {
    add("Improvement activity", "not_calculable", "HRSN screening status not recorded.");
  }

  // Collaborative care
  const proposed = "CY2027 proposal, not final: one arrangement per TIN with at least one shared beneficiary.";
  if (form.pcpLink === "cca") {
    add("Collaborative care", "ok", "Collaborative care arrangement in place.", `Send the visit summary to primary care. ${proposed}`);
  } else if (form.pcpLink === "pcp_no_cca") {
    add("Collaborative care", "action", "Primary care clinician identified, but no collaborative care arrangement.", `Send the visit summary and consider an arrangement. ${proposed}`);
  } else if (form.pcpLink === "none") {
    add("Collaborative care", "action", "No primary care clinician identified.", "Help the patient establish primary care and document the link.");
  } else {
    add("Collaborative care", "not_calculable", "Primary care link not recorded.");
  }

  const entry = makeEntry(id, "manual", findings);
  entry.fields = summarizeFields(form);
  return entry;
}

const NOT_RECORDED_TEXT = "Not recorded";
const BACKEND_UNAVAILABLE_TEXT = "Not available from backend";

const THERAPY_TEXT = { on: "On therapy", off: "Not on therapy", exception: "Documented reason not to" };
const FIELD_SUMMARY = [
  ["Medicare status", (f) => ({ yes: "Original Medicare FFS", no: "Not Original Medicare FFS" })[f.medicareFfs]],
  ["LVEF", (f) => (toNumber(f.lvef) === null ? undefined : `${toNumber(f.lvef)}%`)],
  ["Beta-blocker", (f) => THERAPY_TEXT[f.betaBlocker]],
  ["ACEi / ARB / ARNI", (f) => THERAPY_TEXT[f.raas]],
  ["MRA", (f) => THERAPY_TEXT[f.mra]],
  ["SGLT2 inhibitor", (f) => THERAPY_TEXT[f.sglt2]],
  ["HF admissions (12 mo)", (f) => (toNumber(f.hfAdmissions) === null ? undefined : String(toNumber(f.hfAdmissions)))],
  ["HF ED visits (12 mo)", (f) => (toNumber(f.hfEdVisits) === null ? undefined : String(toNumber(f.hfEdVisits)))],
  ["HRSN screening", (f) => ({ done_none: "Done, no needs", done_needs: "Done, needs identified", not_done: "Not done" })[f.hrsn]],
  ["Primary care / CCA", (f) => ({ cca: "CCA signed", pcp_no_cca: "PCP identified, no CCA", none: "No PCP identified" })[f.pcpLink]],
];

/** Labels of the pre-visit fields the care-gap backend does not return. */
export const PREVISIT_FIELD_LABELS = FIELD_SUMMARY.map(([label]) => label);

/** The key pre-visit fields exactly as entered. A blank answer stays "Not recorded". */
export function summarizeFields(form) {
  return FIELD_SUMMARY.map(([label, read]) => {
    const value = read(form);
    return { label, value: value ?? NOT_RECORDED_TEXT, recorded: value !== undefined };
  });
}

/** The same fields for a backend-only patient: all unavailable, none inferred. */
export function unavailableFields() {
  return PREVISIT_FIELD_LABELS.map((label) => ({ label, value: BACKEND_UNAVAILABLE_TEXT, recorded: false }));
}

/** Whole years between a birth date and a report date (both YYYY-MM-DD), or null if either is unusable. */
export function ageOn(birthDate, asOf) {
  const pattern = /^(\d{4})-(\d{2})-(\d{2})/;
  const birth = pattern.exec(String(birthDate ?? ""));
  const on = pattern.exec(String(asOf ?? ""));
  if (!birth || !on) return null;
  const [by, bm, bd] = birth.slice(1).map(Number);
  const [oy, om, od] = on.slice(1).map(Number);
  const age = oy - by - (om < bm || (om === bm && od < bd) ? 1 : 0);
  return age >= 0 && age <= 120 ? age : null;
}

/** Intake form pre-filled with only what the backend reliably has: the ID and the age from the birth date. */
export function formForBackendPatient(patientId, birthDate, asOf) {
  const age = ageOn(birthDate, asOf);
  return { ...EMPTY_FORM, patientId: String(patientId), age: age === null ? "" : String(age) };
}

/** Keeps a backend patient's reported gaps when their missing fields are entered by hand. */
export function combineWithBackend(manualEntry, backendEntry) {
  const original = backendEntry.backendFindings ?? backendEntry.findings;
  const backendFindings = original
    .filter((item) => item.tag !== "Backend report")
    .map((item) => ({ ...item, tag: `Backend: ${item.tag}` }));
  const entry = makeEntry(manualEntry.id, "combined", [...manualEntry.findings, ...backendFindings]);
  entry.fields = manualEntry.fields;
  entry.asOf = backendEntry.asOf ?? null;
  entry.backendFindings = original;
  entry.name = backendEntry.name;
  // Retain dated FHIR facts for blank manual answers and all extra clinical facts.
  entry.fields = manualEntry.fields.map((field) => field.recorded ? { ...field, source: "Manual entry" } : backendEntry.fields?.find((old) => old.label === field.label) ?? field);
  entry.fields.push(...(backendEntry.fields ?? []).filter((old) => !entry.fields.some((field) => field.label === old.label)));
  return entry;
}

export function sourceLabel(entry) {
  const asOf = entry.asOf ? ` as of ${entry.asOf}` : "";
  if (entry.source === "backend") return `Backend FHIR report${asOf}`;
  if (entry.source === "combined") return `Backend FHIR report${asOf} + manually entered fields`;
  return "Manual entry";
}

/** Wraps a report returned by GET /patients/{id}/care-gaps so it can sit in the same panel. */
export function entryFromBackendReport(patientId, report) {
  if (report?.review) return entryFromReview(patientId, report);
  const gaps = Array.isArray(report?.care_gaps) ? report.care_gaps : [];
  const findings = gaps.map((gap) => ({
    tag: gap.category || gap.rule_id || "Care gap",
    status: gap.status === "not_calculable" ? "not_calculable" : "action",
    title: gap.title || gap.rule_id || "Care gap",
    detail: gap.rule_id ? `Rule ${gap.rule_id}.` : "",
  }));
  if (findings.length === 0) {
    findings.push({
      tag: "Backend report",
      status: "note",
      title: "The backend returned no gap entries.",
      detail: "This does not certify that every measure was calculable or met.",
    });
  }
  const entry = makeEntry(String(patientId), "backend", findings);
  entry.asOf = report?.as_of ?? null;
  entry.fields = unavailableFields();
  entry.name = patientName(report?.patient, String(patientId));
  return entry;
}

function makeEntry(id, source, findings) {
  const sorted = [...findings].sort(
    (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status),
  );
  return {
    id,
    source,
    findings: sorted,
    gapCount: sorted.filter((item) => item.status === "action").length,
    dataNeededCount: sorted.filter((item) => item.status === "not_calculable").length,
  };
}

/** Adds an entry, replacing any earlier entry with the same patient ID. */
export function upsertEntry(panel, entry) {
  return [...panel.filter((item) => item.id !== entry.id), entry];
}

/** Most open actions first, then most missing data, then ID. */
export function sortPanel(panel) {
  return [...panel].sort(
    (a, b) =>
      b.gapCount - a.gapCount ||
      b.dataNeededCount - a.dataNeededCount ||
      a.id.localeCompare(b.id),
  );
}

export function priorityOf(entry) {
  if (entry.gapCount > 0) return { key: "action", label: "ACTION" };
  if (entry.dataNeededCount > 0) return { key: "review", label: "DATA NEEDED" };
  return { key: "", label: "NO OPEN GAPS" };
}

const FOOTER = "Decision support only. Requires clinician review. Not an official CMS result.";

export function renderBriefText(entry) {
  const lines = [
    `Patient ${entry.name || entry.id} - pre-visit brief (${sourceLabel(entry)})`,
    `Patient ID: ${entry.id}`,
    `Open actions: ${entry.gapCount} | Data needed: ${entry.dataNeededCount}`,
    "",
  ];
  for (const item of entry.findings) {
    lines.push(`[${STATUS_LABELS[item.status]}] ${item.tag}: ${item.title}`);
    if (item.detail) lines.push(`    ${item.detail}`);
  }
  if (entry.fields?.length) {
    lines.push("", "Pre-visit fields:");
    for (const field of entry.fields) {
      lines.push(`    ${field.label}: ${field.value}${field.date ? ` (dated ${field.date})` : ""}`);
      if (field.source) lines.push(`      Source: ${field.source}`);
    }
  }
  lines.push("", FOOTER);
  return lines.join("\n");
}

export function renderAllBriefsText(panel) {
  return sortPanel(panel).map(renderBriefText).join("\n\n----------------------------------------\n\n");
}


/** FHIR HumanName: prefer usual/official names, then text or given + family. IDs remain request keys. */
export function patientName(patient, fallback = "Unnamed synthetic patient") {
  const raw = patient?.name;
  if (typeof raw === "string" && raw.trim()) return raw.trim();
  const names = Array.isArray(raw) ? raw : raw && typeof raw === "object" ? [raw] : [];
  const order = [...names].sort((a, b) => ({ usual: 0, official: 1, temp: 2, old: 3, maiden: 4 }[a.use] ?? 2) - ({ usual: 0, official: 1, temp: 2, old: 3, maiden: 4 }[b.use] ?? 2));
  for (const name of order) {
    if (typeof name.text === "string" && name.text.trim()) return name.text.trim();
    const parts = [...(Array.isArray(name.given) ? name.given : []), name.family].filter((part) => typeof part === "string" && part.trim());
    if (parts.length) return parts.join(" ");
  }
  return fallback;
}

export function patientOptionLabel(patient, patients) {
  const name = patientName(patient, `Unnamed synthetic patient (${patient.patient_id})`);
  const duplicate = patients.filter((item) => patientName(item, "") === name).length > 1;
  return duplicate ? `${name} (${patient.patient_id})` : name;
}

const BACKEND_FIELD_KEYS = {
  "Medicare status": "medicare_ffs", "LVEF": "lvef",
  "Beta-blocker": "beta_blocker", "ACEi / ARB / ARNI": "raas_therapy",
  "MRA": "mra", "SGLT2 inhibitor": "sglt2_inhibitor",
  "HF admissions (12 mo)": "hf_admissions", "HF ED visits (12 mo)": "hf_ed_visits",
  "HRSN screening": "hrsn_screening", "Primary care / CCA": "primary_care_link",
};

function reviewField(field, label = field.label) {
  const recorded = field.status === "available" && field.value !== null && field.value !== undefined;
  return { label, recorded, date: field.date, source: field.source,
    value: recorded ? `${field.value}${field.unit ? ` ${field.unit}` : ""}` : `Not available from backend${field.reason ? ` — ${field.reason}` : ""}` };
}

/** Maps structured backend outcomes to the same brief layout, without recomputing them in the browser. */
export function entryFromReview(patientId, report) {
  const review = report.review;
  const statusMap = { needs_action: "action", ok: "ok", exception: "ok", not_applicable: "not_applicable", not_calculable: "not_calculable", cms_computed: "note" };
  const findings = (review.measures ?? []).map((measure) => ({
    tag: measure.measure_id,
    status: statusMap[measure.status] ?? "not_calculable",
    title: `${measure.status_label}: ${measure.summary}`,
    detail: [measure.basis_label, ...(measure.evidence ?? []).map((e) => `${e.label}: ${e.value}${e.date ? ` (${e.date})` : ""}`)].filter(Boolean).join(" · "),
  }));
  for (const item of review.reminders ?? []) findings.push({ tag: "Monitoring reminder", status: "action", title: item.title, detail: item.summary });
  for (const item of review.drivers ?? []) findings.push({ tag: "Driver / data check", status: item.kind === "action" ? "action" : "not_calculable", title: item.finding || item.title, detail: [item.action, item.rationale].filter(Boolean).join(" ") });
  if (!findings.length) findings.push({ tag: "Backend report", status: "note", title: "No review outcomes returned.", detail: "This does not certify that all measures were met." });
  const entry = makeEntry(String(patientId), "backend", findings);
  entry.name = patientName(report.patient, String(patientId));
  entry.asOf = review.as_of ?? report.as_of;
  const fields = review.clinical_fields ?? [];
  entry.fields = PREVISIT_FIELD_LABELS.map((label) => {
    const field = fields.find((item) => item.key === BACKEND_FIELD_KEYS[label]);
    return field ? reviewField(field, label) : { label, recorded: false, value: "Not available from backend" };
  });
  entry.fields.push(...fields.filter((field) => !Object.values(BACKEND_FIELD_KEYS).includes(field.key)).map((field) => reviewField(field)));
  return entry;
}
