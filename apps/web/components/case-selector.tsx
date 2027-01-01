"use client";

import { useEffect, useState } from "react";

import { inputClass, labelClass } from "@/components/ui";
import { listCases } from "@/lib/api";
import type { CaseSummary } from "@/lib/types";

function compactName(...parts: Array<string | null | undefined>) {
  return parts.map((part) => part?.trim()).filter(Boolean).join(" ");
}

function casePersonLabel(caseSummary: CaseSummary) {
  const beneficiaryName = compactName(caseSummary.beneficiary?.first_name, caseSummary.beneficiary?.last_name);
  const petitionerName = compactName(caseSummary.petitioner?.first_name, caseSummary.petitioner?.last_name);
  const firstNames = compactName(caseSummary.beneficiary?.first_name, caseSummary.petitioner?.first_name);

  if (beneficiaryName && petitionerName) {
    return `${beneficiaryName} + ${petitionerName}`;
  }
  if (firstNames) {
    return firstNames;
  }
  return caseSummary.case_name;
}

// Some saved facts hold a two-letter country code; show the country name instead.
export function displayCountry(value: string | null | undefined) {
  if (!value) {
    return null;
  }
  if (/^[A-Z]{2}$/.test(value)) {
    try {
      return new Intl.DisplayNames(["en"], { type: "region" }).of(value) ?? value;
    } catch {
      return value;
    }
  }
  if (value === value.toUpperCase()) {
    return value.toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
  }
  return value;
}

function formatCaseSelectLabel(caseSummary: CaseSummary) {
  return [
    casePersonLabel(caseSummary),
    displayCountry(caseSummary.country_of_focus),
    caseSummary.readiness_label !== "Not started" ? caseSummary.readiness_label : null,
  ]
    .filter(Boolean)
    .join(" \u00b7 ");
}

export function CaseSelector({
  selectedCaseId,
  onSelect,
  disabled = false,
  label,
}: {
  selectedCaseId: string;
  onSelect: (caseSummary: CaseSummary) => void;
  disabled?: boolean;
  label: string;
}) {
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listCases()
      .then((payload) => {
        if (!cancelled) {
          setCases(payload);
          setErrorMessage(null);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setErrorMessage(error instanceof Error ? error.message : "Could not load saved cases.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const selectedValue = cases.some((caseSummary) => caseSummary.id === selectedCaseId) ? selectedCaseId : "";

  function handleSelect(caseId: string) {
    const selectedCase = cases.find((caseSummary) => caseSummary.id === caseId);
    if (selectedCase) {
      onSelect(selectedCase);
    }
  }

  return (
    <label className="grid gap-1.5">
      <span className={labelClass}>{label}</span>
      <select
        value={selectedValue}
        onChange={(event) => handleSelect(event.target.value)}
        disabled={disabled || isLoading || !cases.length}
        className={inputClass}
      >
        <option value="">{isLoading ? "Loading cases..." : cases.length ? "Choose a case" : "No saved cases found"}</option>
        {cases.map((caseSummary) => (
          <option key={caseSummary.id} value={caseSummary.id}>
            {formatCaseSelectLabel(caseSummary)}
          </option>
        ))}
      </select>
      {errorMessage ? <span role="alert" className="text-xs text-red-800">
          Could not load saved cases. {errorMessage}
        </span> : null}
    </label>
  );
}
