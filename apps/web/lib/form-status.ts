import { useSyncExternalStore } from "react";

import { getFormFillPreview, getI485FormFillPreview, getPrescreenState } from "@/lib/api";
import { packetFormsForIncluded, type PacketFormKey } from "@/lib/packet-form-flow";

// missing is null when the form could not be checked.
export type FormStatus = { missing: number | null };
export type FormStatuses = Partial<Record<PacketFormKey, FormStatus>>;

const cache = new Map<string, Promise<FormStatuses>>();
const listeners = new Set<() => void>();
let version = 0;

// Missing required answers per packet form, from the backend fill previews. Shared by the
// step bar and the form tabs so one page load asks once.
export function loadFormStatuses(caseId: string): Promise<FormStatuses> {
  const cached = cache.get(caseId);
  if (cached) {
    return cached;
  }
  const request = getPrescreenState(caseId)
    .then(async (prescreen) => {
      const options = packetFormsForIncluded(prescreen.evaluation.included_forms);
      const entries = await Promise.all(
        options.map(async (option) => {
          const preview = await (option.formKey === "i485"
            ? getI485FormFillPreview(caseId)
            : getFormFillPreview(caseId, option.formKey)
          ).catch(() => null);
          return [option.formKey, { missing: preview ? preview.missing_required_count : null }] as const;
        }),
      );
      if (entries.some(([, status]) => status.missing === null)) {
        forgetRequest();
      }
      return Object.fromEntries(entries) as FormStatuses;
    });
  // A failed check is asked again next time.
  function forgetRequest() {
    if (cache.get(caseId) === request) {
      cache.delete(caseId);
    }
  }
  request.catch(forgetRequest);
  cache.set(caseId, request);
  return request;
}

export function forgetFormStatuses(caseId: string) {
  cache.delete(caseId);
  version += 1;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

// Changes after each save, so a component that stays on screen knows to load the statuses again.
export function useFormStatusVersion() {
  return useSyncExternalStore(
    subscribe,
    () => version,
    () => version,
  );
}
