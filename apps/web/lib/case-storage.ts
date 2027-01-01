const CASE_STORAGE_KEY = "lucy-case-id";

export const CASE_NOT_FOUND_MESSAGE =
  "Could not find that case on this computer. It may have been deleted, or the link came from another computer. Open a saved case below.";

export function getSavedCaseId() {
  return window.localStorage.getItem(CASE_STORAGE_KEY);
}

export function rememberCaseId(caseId: string) {
  window.localStorage.setItem(CASE_STORAGE_KEY, caseId);
}

export function clearSavedCaseId() {
  window.localStorage.removeItem(CASE_STORAGE_KEY);
}
