"use client";

import { useState } from "react";
import { buttonClass } from "@/components/ui";
import type { I485Question } from "@/lib/types";

const LIST_ANSWER_TYPES = ["address_list", "employment_history_list", "benefit_history_list", "entry_list"];

export function isStructuredList(question: I485Question) {
  return LIST_ANSWER_TYPES.includes(question.answer_type) && Boolean(question.entry_fields?.length);
}

function fieldValue(value: unknown) {
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  return "";
}

function repeatableEntries(value: unknown): Record<string, unknown>[] {
  if (Array.isArray(value)) {
    return value.filter((entry): entry is Record<string, unknown> => Boolean(entry) && typeof entry === "object" && !Array.isArray(entry));
  }
  if (typeof value === "string" && value.trim()) {
    return [{ notes: value.trim() }];
  }
  return [];
}

function structuredEntry(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  if (typeof value === "string" && value.trim()) {
    return { line1: value.trim() };
  }
  return {};
}

export function hasMeaningfulEntryValue(value: unknown) {
  if (value === null || value === undefined || value === "" || value === false) {
    return false;
  }
  if (Array.isArray(value)) {
    return value.length > 0;
  }
  if (typeof value === "object") {
    return Object.values(value).some(hasMeaningfulEntryValue);
  }
  return true;
}

export function cleanQuestionAnswer(question: I485Question, value: unknown) {
  if (isStructuredList(question)) {
    const entries = repeatableEntries(value).filter((entry) => Object.values(entry).some(hasMeaningfulEntryValue));
    return entries.length ? entries : undefined;
  }
  if (question.answer_type === "address" && question.entry_fields?.length) {
    const entry = structuredEntry(value);
    return Object.values(entry).some(hasMeaningfulEntryValue) ? entry : undefined;
  }
  return value;
}

function emptyRepeatableEntry(question: I485Question) {
  return Object.fromEntries((question.entry_fields ?? []).map((field) => [field.key, field.type === "boolean" ? false : ""]));
}

const OTHER_CHOICE = "__other__";
const fieldClass =
  "h-10 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink transition-colors hover:border-ink/40";

export function SelectControl({
  question,
  value,
  onChange,
}: {
  question: I485Question;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const [choseOther, setChoseOther] = useState(false);
  const text = fieldValue(value);
  const isListed = question.options.some((option) => option.value === text);
  const showsOther = Boolean(question.allow_other) && !isListed && (choseOther || text !== "");
  return (
    <div className="grid gap-2">
      <select
        aria-label={question.label}
        value={showsOther ? OTHER_CHOICE : text}
        onChange={(event) => {
          const isOther = event.target.value === OTHER_CHOICE;
          setChoseOther(isOther);
          onChange(isOther ? "" : event.target.value);
        }}
        className={fieldClass}
      >
        <option value="">Select</option>
        {question.options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
        {question.allow_other ? <option value={OTHER_CHOICE}>Other, type it</option> : null}
      </select>
      {showsOther ? (
        <input
          aria-label={`${question.label}: other`}
          type="text"
          value={text}
          onChange={(event) => {
            setChoseOther(true);
            onChange(event.target.value);
          }}
          className={fieldClass}
        />
      ) : null}
    </div>
  );
}

export function DateControl({
  question,
  value,
  onChange,
}: {
  question: I485Question;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const isAlternate = Boolean(question.alternate_value) && value === question.alternate_value;
  return (
    <div className="grid gap-2">
      <input
        aria-label={question.label}
        type="date"
        value={isAlternate ? "" : fieldValue(value)}
        disabled={isAlternate}
        onChange={(event) => onChange(event.target.value)}
        className={fieldClass}
      />
      {question.alternate_value ? (
        <label className="flex items-center gap-2 text-sm text-ink">
          <input
            type="checkbox"
            checked={isAlternate}
            onChange={(event) => onChange(event.target.checked ? question.alternate_value : "")}
            className="h-4 w-4 rounded border-ink/30 text-pine"
          />
          The record shows {question.alternate_value} instead of a date
        </label>
      ) : null}
    </div>
  );
}

export function RepeatableHistoryControl({
  question,
  value,
  onChange,
}: {
  question: I485Question;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const fields = question.entry_fields ?? [];
  const entries = repeatableEntries(value);
  // Optional lists start empty so their per-entry required markers do not read as required questions.
  const visibleEntries = entries.length ? entries : question.required ? [emptyRepeatableEntry(question)] : [];
  const formEntryLimit = question.form_entry_limit ?? null;
  const overflowCount = formEntryLimit === null ? 0 : Math.max(0, visibleEntries.length - formEntryLimit);

  function updateEntry(index: number, key: string, nextValue: unknown) {
    const nextEntries = visibleEntries.map((entry, entryIndex) =>
      entryIndex === index ? { ...entry, [key]: nextValue } : entry,
    );
    onChange(nextEntries);
  }

  function removeEntry(index: number) {
    const nextEntries = visibleEntries.filter((_, entryIndex) => entryIndex !== index);
    onChange(nextEntries.length ? nextEntries : []);
  }

  return (
    <div className="grid gap-3">
      {overflowCount ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs font-semibold text-amber-950">
          {overflowCount} {overflowCount === 1 ? "entry" : "entries"} beyond the on-form slot should be reviewed for{" "}
          {question.overflow_pdf_ref ?? "additional information"}.
        </p>
      ) : null}
      {!visibleEntries.length ? (
        <p className="rounded-lg border border-dashed border-line-strong px-3 py-2.5 text-sm text-muted">
          None added. Add an entry only if this applies.
        </p>
      ) : null}
      {visibleEntries.map((entry, index) => {
        const isOverflow = formEntryLimit !== null && index >= formEntryLimit;
        return (
          <div key={index} className="grid gap-3 rounded-lg border border-line bg-white p-3">
            <div className="flex items-center justify-between gap-3">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted">
                Entry {index + 1}{isOverflow ? ` \u00b7 ${question.overflow_pdf_ref ?? "additional information"}` : ""}
              </p>
              {visibleEntries.length > 1 || !question.required ? (
                <button
                  type="button"
                  onClick={() => removeEntry(index)}
                  className={buttonClass("ghost", "sm", "text-red-800 hover:bg-red-50")}
                >
                  Remove
                </button>
              ) : null}
            </div>
            {typeof entry.notes === "string" && entry.notes.trim() && !fields.some((field) => field.key === "notes") ? (
              <div className="flex items-start justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
                <p>
                  <span className="font-semibold">Saved earlier as free text, and prints in {question.overflow_pdf_ref ?? "additional information"}:</span>{" "}
                  {entry.notes}
                </p>
                <button
                  type="button"
                  onClick={() => updateEntry(index, "notes", "")}
                  className="shrink-0 rounded-lg border border-amber-300 px-3 py-1 font-semibold"
                >
                  Remove note
                </button>
              </div>
            ) : null}
            <div className="grid gap-3 md:grid-cols-2">
              {fields.map((field) => {
                const fieldLabel = `${field.label}${field.required ? " *" : ""}`;
                if (field.type === "textarea") {
                  return (
                    <label key={field.key} className="grid gap-1 md:col-span-2">
                      <span className="text-sm font-medium text-ink">{fieldLabel}</span>
                      <textarea
                        value={fieldValue(entry[field.key])}
                        onChange={(event) => updateEntry(index, field.key, event.target.value)}
                        rows={2}
                        className="w-full rounded-lg border border-line-strong bg-white px-3 py-2 text-sm leading-6 text-ink transition-colors hover:border-ink/40"
                      />
                    </label>
                  );
                }
                if (field.type === "select") {
                  return (
                    <label key={field.key} className="grid gap-1">
                      <span className="text-sm font-medium text-ink">{fieldLabel}</span>
                      <select
                        value={fieldValue(entry[field.key])}
                        onChange={(event) => updateEntry(index, field.key, event.target.value)}
                        className="h-10 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink transition-colors hover:border-ink/40"
                      >
                        <option value="">Select</option>
                        {(field.options ?? []).map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  );
                }
                if (field.type === "boolean") {
                  return (
                    <label key={field.key} className="flex items-center gap-2 rounded-lg border border-line bg-paper px-3 py-2 text-sm text-ink">
                      <input
                        type="checkbox"
                        checked={entry[field.key] === true}
                        onChange={(event) => updateEntry(index, field.key, event.target.checked)}
                        className="h-4 w-4 rounded border-ink/30 text-pine"
                      />
                      {fieldLabel}
                    </label>
                  );
                }
                return (
                  <label key={field.key} className="grid gap-1">
                    <span className="text-sm font-medium text-ink">{fieldLabel}</span>
                    <input
                      type={field.type === "date" ? "date" : "text"}
                      value={fieldValue(entry[field.key])}
                      onChange={(event) => updateEntry(index, field.key, event.target.value)}
                      className="h-10 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink transition-colors hover:border-ink/40"
                    />
                  </label>
                );
              })}
            </div>
          </div>
        );
      })}
      <button
        type="button"
        onClick={() => onChange([...visibleEntries, emptyRepeatableEntry(question)])}
        className={buttonClass("secondary", "sm", "w-fit")}
      >
        + Add {visibleEntries.length ? "another entry" : "an entry"}
      </button>
    </div>
  );
}

export function StructuredAddressControl({
  question,
  value,
  onChange,
}: {
  question: I485Question;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const fields = question.entry_fields ?? [];
  const entry = structuredEntry(value);

  function updateField(key: string, nextValue: unknown) {
    onChange({ ...entry, [key]: nextValue });
  }

  return (
    <div className="grid gap-3 rounded-lg border border-line bg-white p-3 md:grid-cols-2">
      {fields.map((field) => {
        const fieldLabel = `${field.label}${field.required ? " *" : ""}`;
        if (field.type === "select") {
          return (
            <label key={field.key} className="grid gap-1">
              <span className="text-sm font-medium text-ink">{fieldLabel}</span>
              <select
                value={fieldValue(entry[field.key])}
                onChange={(event) => updateField(field.key, event.target.value)}
                className="h-10 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink transition-colors hover:border-ink/40"
              >
                <option value="">Select</option>
                {(field.options ?? []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          );
        }
        if (field.type === "boolean") {
          return (
            <label key={field.key} className="flex items-center gap-2 rounded-lg border border-line bg-paper px-3 py-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={entry[field.key] === true}
                onChange={(event) => updateField(field.key, event.target.checked)}
                className="h-4 w-4 rounded border-ink/30 text-pine"
              />
              {fieldLabel}
            </label>
          );
        }
        return (
          <label key={field.key} className="grid gap-1">
            <span className="text-sm font-medium text-ink">{fieldLabel}</span>
            <input
              type={field.type === "date" ? "date" : "text"}
              value={fieldValue(entry[field.key])}
              onChange={(event) => updateField(field.key, event.target.value)}
              className="h-10 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink transition-colors hover:border-ink/40"
            />
          </label>
        );
      })}
    </div>
  );
}
