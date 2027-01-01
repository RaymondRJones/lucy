export function formatStatus(value: string) {
  return value.replaceAll("_", " ");
}

// Text for an input. Lists, objects, and booleans have none.
export function fieldValue(value: unknown) {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}
