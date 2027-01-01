const CASE_STORAGE_KEY = "lucy-case-id";
const LEGACY_CASE_STORAGE_KEY = "green-card-packet-case-id";

export const CASE_NOT_FOUND_MESSAGE =
  "Could not find that case on this computer. It may have been deleted, or the link came from another computer. Open a saved case below.";

export function getSavedCaseId() {
  const savedCaseId = window.localStorage.getItem(CASE_STORAGE_KEY);
  if (savedCaseId) {
    return savedCaseId;
  }
  const legacyCaseId = window.localStorage.getItem(LEGACY_CASE_STORAGE_KEY);
  if (legacyCaseId) {
    window.localStorage.setItem(CASE_STORAGE_KEY, legacyCaseId);
  }
  return legacyCaseId;
}

export function rememberCaseId(caseId: string) {
  window.localStorage.setItem(CASE_STORAGE_KEY, caseId);
}

export function clearSavedCaseId() {
  window.localStorage.removeItem(CASE_STORAGE_KEY);
  window.localStorage.removeItem(LEGACY_CASE_STORAGE_KEY);
}
