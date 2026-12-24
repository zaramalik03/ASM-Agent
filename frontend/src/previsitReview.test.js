// Test manual review validation, patient labels, backend merging, and copied briefs
// Run from the frontend folder with: node --test src/previsitReview.test.js
import test from "node:test";
import assert from "node:assert/strict";
import {
  EMPTY_FORM,
  patientName,
  patientOptionLabel,
  ageOn,
  combineWithBackend,
  formForBackendPatient,
  renderBriefText,
  entryFromBackendReport,
  renderAllBriefsText,
  reviewPatient,
  sortPanel,
  upsertEntry,
  validateForm,
} from "./previsitReview.js";

const form = (values) => ({ ...EMPTY_FORM, patientId: "ZM-01", ...values });
const line = (entry, tag) => entry.findings.filter((item) => item.tag === tag);

test("patient ID must be initials or an internal ID, never a name", () => {
  assert.equal(validateForm(form({})).length, 0);
  assert.equal(validateForm(form({ patientId: "" })).length, 1);
  assert.equal(validateForm(form({ patientId: "Jane Smith" })).length, 1);
});

test("out-of-range numbers are rejected instead of reviewed", () => {
  assert.equal(validateForm(form({ daysSinceDischarge: "-3" })).length, 1);
  assert.equal(validateForm(form({ lvef: "150" })).length, 1);
  assert.equal(validateForm(form({ sbp: "abc" })).length, 1);
});

test("a blank form produces no OK lines and no actions: nothing is guessed", () => {
  const entry = reviewPatient(form({}));
  assert.equal(entry.gapCount, 0);
  assert.equal(entry.findings.filter((item) => item.status === "ok").length, 0);
  assert.ok(entry.dataNeededCount >= 8);
});

test("Q008 and Q005 apply at LVEF 40% or lower", () => {
  const low = reviewPatient(form({ lvef: "40", betaBlocker: "off", raas: "on" }));
  assert.equal(line(low, "Q008")[0].status, "action");
  assert.equal(line(low, "Q005")[0].status, "ok");
  const high = reviewPatient(form({ lvef: "41", betaBlocker: "off", raas: "off" }));
  assert.equal(line(high, "Q008")[0].status, "not_applicable");
  assert.equal(line(high, "Q005")[0].status, "not_applicable");
  const exception = reviewPatient(form({ lvef: "30", betaBlocker: "exception" }));
  assert.equal(line(exception, "Q008")[0].status, "ok");
});

test("Q236 needs hypertension, age 18-85 and BP under 140/90", () => {
  const base = { hypertension: "yes", age: "70" };
  assert.equal(line(reviewPatient(form({ ...base, sbp: "139", dbp: "89" })), "Q236")[0].status, "ok");
  assert.equal(line(reviewPatient(form({ ...base, sbp: "140", dbp: "80" })), "Q236")[0].status, "action");
  assert.equal(line(reviewPatient(form({ ...base, sbp: "120", dbp: "90" })), "Q236")[0].status, "action");
  assert.equal(line(reviewPatient(form({ ...base })), "Q236")[0].status, "action");
  assert.equal(line(reviewPatient(form({ ...base, age: "86", sbp: "150", dbp: "95" })), "Q236")[0].status, "not_applicable");
});

test("high BP without hypertension is a reminder, not a Q236 result", () => {
  const entry = reviewPatient(form({ hypertension: "no", sbp: "150", dbp: "80" }));
  assert.equal(line(entry, "Q236")[0].status, "not_applicable");
  assert.equal(line(entry, "BP reminder")[0].status, "action");
});

test("Q377 counts only a structured EHR field", () => {
  assert.equal(line(reviewPatient(form({ functionalStatus: "structured" })), "Q377")[0].status, "ok");
  assert.equal(line(reviewPatient(form({ functionalStatus: "unstructured" })), "Q377")[0].status, "action");
  assert.equal(line(reviewPatient(form({ functionalStatus: "no" })), "Q377")[0].status, "action");
  assert.equal(line(reviewPatient(form({})), "Q377")[0].status, "not_calculable");
});

test("Q492 and cost lines are driver flags and never a score", () => {
  const entry = reviewPatient(form({ hfAdmissions: "5", hfEdVisits: "3", daysSinceDischarge: "3", followUp7: "no", echos: "2" }));
  assert.equal(line(entry, "Q492")[0].status, "action");
  assert.equal(line(entry, "Q492 / transition").filter((item) => item.status === "action").length, 2);
  assert.equal(line(entry, "Cost (EBCM)")[0].status, "action");
  const text = renderAllBriefsText([entry]);
  assert.match(text, /no score is estimated/);
  assert.doesNotMatch(text, /\d+(\.\d+)?\s?%\s?(score|risk)/i);
  const calm = reviewPatient(form({ hfAdmissions: "1", hfEdVisits: "0", echos: "1" }));
  assert.equal(line(calm, "Q492")[0].status, "ok");
  assert.equal(line(calm, "Q492 / transition").length, 0);
});

test("collaborative care lines label the CY2027 item as a proposal", () => {
  const entry = reviewPatient(form({ pcpLink: "cca" }));
  assert.match(line(entry, "Collaborative care")[0].detail, /proposal, not final/);
});

test("panel replaces a repeated patient ID and lists most open actions first", () => {
  const few = reviewPatient(form({ patientId: "A1", hrsn: "not_done" }));
  const many = reviewPatient(form({ patientId: "B2", hrsn: "not_done", pcpLink: "none", functionalStatus: "no" }));
  let panel = upsertEntry(upsertEntry([], few), many);
  panel = upsertEntry(panel, reviewPatient(form({ patientId: "A1", hrsn: "done_none" })));
  assert.equal(panel.length, 2);
  assert.deepEqual(sortPanel(panel).map((item) => item.id), ["B2", "A1"]);
  const text = renderAllBriefsText(panel);
  assert.ok(text.indexOf("Patient B2") < text.indexOf("Patient A1"));
});

test("a backend report keeps not-calculable items separate from gaps", () => {
  const entry = entryFromBackendReport("abc", {
    as_of: "2010-12-31",
    care_gaps: [
      { rule_id: "Q008", title: "Beta-blocker missing", status: "open" },
      { rule_id: "Q377", title: "Functional status", status: "not_calculable" },
    ],
  });
  assert.equal(entry.gapCount, 1);
  assert.equal(entry.dataNeededCount, 1);
  assert.equal(entryFromBackendReport("abc", { care_gaps: [] }).gapCount, 0);
});

test("pre-visit fields show what was entered and never fill a blank", () => {
  const entry = reviewPatient(form({ medicareFfs: "yes", lvef: "35", betaBlocker: "on", hfAdmissions: "0", pcpLink: "cca" }));
  const value = (label) => entry.fields.find((field) => field.label === label);
  assert.equal(value("Medicare status").value, "Original Medicare FFS");
  assert.equal(value("LVEF").value, "35%");
  assert.equal(value("Beta-blocker").value, "On therapy");
  assert.equal(value("HF admissions (12 mo)").value, "0");
  assert.equal(value("Primary care / CCA").value, "CCA signed");
  assert.equal(value("HRSN screening").value, "Not recorded");
  assert.equal(value("HRSN screening").recorded, false);
  assert.match(renderBriefText(entry), /LVEF: 35%/);
});

test("a backend-only patient lists every pre-visit field as unavailable", () => {
  const entry = entryFromBackendReport("abc", { care_gaps: [] });
  assert.equal(entry.fields.length, 10);
  assert.ok(entry.fields.every((field) => field.value === "Not available from backend" && !field.recorded));
});

test("the form for a backend patient carries only the ID and the age from the birth date", () => {
  assert.equal(ageOn("1950-06-15", "2010-06-14"), 59);
  assert.equal(ageOn("1950-06-15", "2010-06-15"), 60);
  assert.equal(ageOn(undefined, "2010-06-15"), null);
  const id = "9662d3d3-ad12-97c8-5b36-75eb052b6e04";
  const filled = formForBackendPatient(id, "1950-06-15", "2010-12-31");
  assert.deepEqual(filled, { ...EMPTY_FORM, patientId: id, age: "60" });
  assert.equal(validateForm(filled).length, 0);
});

test("entering fields for a backend patient keeps the backend's gaps", () => {
  const backend = entryFromBackendReport("abc", {
    as_of: "2010-12-31",
    care_gaps: [{ rule_id: "Q008", title: "Beta-blocker missing", status: "open" }],
  });
  const manual = reviewPatient(form({ patientId: "abc", hrsn: "not_done" }));
  const combined = combineWithBackend(manual, backend);
  assert.equal(combined.source, "combined");
  assert.equal(combined.gapCount, 2);
  assert.ok(combined.findings.some((item) => item.tag === "Backend: Q008"));
  assert.equal(combined.fields.find((field) => field.label === "HRSN screening").value, "Not done");
  const again = combineWithBackend(reviewPatient(form({ patientId: "abc", hrsn: "done_none" })), combined);
  assert.equal(again.gapCount, 1);
});


test("synthetic names label the dropdown but IDs remain unique", () => {
  const patients = [
    { patient_id: "one", name: [{ use: "official", given: ["Synthetic", "A"], family: "Person" }] },
    { patient_id: "two", name: [{ text: "Synthetic A Person" }] },
    { patient_id: "three", name: [{ given: ["Other"], family: "Person" }] },
  ];
  assert.equal(patientName(patients[0]), "Synthetic A Person");
  assert.equal(patientOptionLabel(patients[0], patients), "Synthetic A Person (one)");
  assert.equal(patientOptionLabel(patients[2], patients), "Other Person");
  assert.equal(patientOptionLabel({patient_id: "none"}, patients), "Unnamed synthetic patient (none)");
});

test("structured FHIR outcomes and dated fields appear in copied briefs without guessed values", () => {
  const entry = entryFromBackendReport("one", {
    patient: {name: [{text: "Synthetic Person"}]},
    as_of: "2026-12-24", care_gaps: [],
    review: {as_of: "2026-12-24", measures: [
      {measure_id: "Q008", status: "not_calculable", status_label: "Not calculable", summary: "LVEF missing"},
      {measure_id: "Q236", status: "needs_action", status_label: "Needs action", summary: "BP elevated"},
      {measure_id: "Q492", status: "cms_computed", status_label: "Computed by CMS", summary: "CMS computes this from claims"},
    ], clinical_fields: [
      {key: "lvef", label: "LVEF", status: "available", value: 35, unit: "%", date: "2026-12-01", source: "Observation LOINC 10230-1"},
      {key: "hf_admissions", status: "available", value: 0, source: "Dated encounters in this data source"},
      {key: "medicare_ffs", status: "unavailable", reason: "No coded coverage"},
    ]},
  });
  assert.equal(entry.gapCount, 1);
  assert.equal(entry.dataNeededCount, 1);
  assert.equal(entry.fields.find(f => f.label === "HF admissions (12 mo)").value, "0");
  assert.equal(entry.fields.find(f => f.label === "Medicare status").recorded, false);
  const text = renderBriefText(entry);
  assert.match(text, /Patient Synthetic Person/);
  assert.match(text, /Patient ID: one/);
  assert.match(text, /35 % \(dated 2026-12-01\)/);
  assert.match(text, /Source: Observation LOINC 10230-1/);
  const combined = combineWithBackend(reviewPatient(form({patientId: "one", hrsn: "not_done"})), entry);
  assert.equal(combined.name, "Synthetic Person");
  assert.equal(combined.fields.find(f => f.label === "LVEF").value, "35 %");
  assert.equal(combined.fields.find(f => f.label === "HRSN screening").value, "Not done");
});
