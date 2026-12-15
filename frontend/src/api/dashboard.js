import { apiGet } from "./client";

export function getDashboardSummary() {
  return apiGet("/reports/care-gaps");
}