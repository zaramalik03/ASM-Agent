const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

async function request(endpoint, options = {}) {
  const headers = { ...options.headers };
  if (options.body) headers["Content-Type"] = "application/json";

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let message = `Backend request failed (${response.status})`;
    try {
      const error = await response.json();
      message = error.detail || message;
    } catch {
      // Keep the HTTP status when the response is not JSON.
    }
    throw new Error(message);
  }

  return response.json();
}

export const api = {
  health: () => request("/health"),
  getOpsSummary: () => request("/ops/summary"),
  getPatients: () => request("/patients"),
  getPatient: (id) => request(`/patients/${encodeURIComponent(id)}`),
  getPatientCareGapReport: (id) =>
    request(`/reports/patients/${encodeURIComponent(id)}/care-gaps`),
  getCareGapReport: () => request("/reports/care-gaps"),
  getPatientGaps: (id) =>
    request(`/patients/${encodeURIComponent(id)}/care-gaps`),
  getCDSServices: () => request("/cds-services"),
  runPatientViewHook: (patientId) =>
    request("/cds-services/care-gaps", {
      method: "POST",
      body: JSON.stringify({
        hook: "patient-view",
        hookInstance: crypto.randomUUID(),
        context: {
          userId: "Practitioner/demo",
          patientId,
        },
      }),
    }),
};
