# API Spec

## Base URL

- Local API: `http://localhost:8000`
- Prefix: `/api/v1`

## Who can call the API

The API has no login, so it refuses requests that other websites could send through the user's browser.

- `Host` must name an entry in `GREEN_CARD_PACKET_ALLOWED_HOSTS` (default `localhost` and `127.0.0.1`, any port). Anything
  else returns 400 with the text `Invalid host header`. This stops DNS rebinding.
- Every method except `GET`, `HEAD`, and `OPTIONS` checks where the request came from. An `Origin` header must be listed in
  `GREEN_CARD_PACKET_CORS_ORIGINS` or be the API's own address, such as `/docs`. Without `Origin`, a `Sec-Fetch-Site`
  header must be `same-origin` or `none`. Anything else returns 403 with a `detail` message, before the route runs.
- `GET` routes do not change case data and have no origin check, because generated PDFs open as plain links. CORS still
  stops other sites from reading the replies.
- Requests with neither header, such as curl, Postman, and tests, are allowed. These checks do not stop other programs on
  the same computer or, in LAN mode, other devices on the network.

Both settings are JSON lists. `npm run dev:lan` sets them for the LAN address and shared name.


## Validation errors

- a request that does not match the schema returns 422 with `detail` entries of `type`, `loc`, and `msg` only; submitted values are left out because they can include card and bank numbers

## Core routes

### Case management

- `POST /cases`
  - create a new packet workspace
- `GET /cases`
  - list all cases, newest first
- `GET /cases/{case_id}`
  - fetch case summary, participants, marriage snapshot, and counts
- `PATCH /cases/{case_id}`
  - update case-level metadata; a field that is left out stays as it is, `null` clears an email or `country_of_focus`, and a `null` `case_name` returns 422
- `DELETE /cases/{case_id}`
  - permanently delete the case's records (also erased from the SQLite file), uploaded files, and generated PDFs, and return `kept_files` for any file that could not be deleted
- `DELETE /cases/{case_id}/payment-files`
  - delete generated Form G-1450 and G-1650 PDFs and any packet that contains a payment form, and return `deleted_count` and `kept_files`; an uploaded payment PDF is kept
- `POST /cases/{case_id}/invite`
  - create a collaborator invitation record

### Intake

- `POST /cases/{case_id}/intake/step`
  - save or replace one intake step payload; a household size that is not a whole number of 1 or more, a non-numeric annual income, or an invalid marriage date returns 422. The prescreen and form page saves apply the same checks
- `GET /cases/{case_id}/intake`
  - return step history plus merged intake state
- `POST /cases/{case_id}/intake/submit`
  - validate required intake fields and generate the checklist

### Guided prescreen

- `GET /content/prescreen`
  - return the source-dated happy-path prescreen question map, including USCIS source metadata verified on `2026-05-01`
  - question entries can be single-answer controls, multi-select screens, or `field_group` blocks with per-field mappings for larger intake moments such as entry details and sponsor support
  - the MVP question map follows `branching-logic.md` for the spouse-of-U.S.-citizen path: case basis, physical presence, entry type, current status, I-130 branch, identity, address, marriage, evidence, financial support, medical exam, and high-risk review screens
- `GET /cases/{case_id}/prescreen`
  - return saved prescreen answers, answer-source hints for smart defaults, visible questions, eliminated questions, happy-path flags, included form branches, and eliminated form branches
- `POST /cases/{case_id}/prescreen`
  - save prescreen answers into the isolated `prescreen` intake step, project explainable branch facts into merged intake, and recalculate the branch response
  - if the case already has a checklist, rebuild it so changed answers add or drop items; item completion statuses are kept. The I-485 and supplemental form page saves do the same
  - the I-130 branch keeps Forms I-130 and I-130A active when `i130_filing_status` is `not_filed`; if the petition is already `pending` or `approved`, it eliminates those draft forms and asks for receipt or approval evidence, filing date, or approval date instead
  - if the I-130 answer is denied/revoked/withdrawn or another critical happy-path gate is triggered, the response marks the branch as `blocked_needs_review` and pauses generated form actions
  - entry-type flags distinguish normal visa admission from ESTA/VWP or parole review warnings and entered-without-inspection blockers

### I-485 ingestion questionnaire

- `GET /content/i485-questionnaire`
  - return the source-backed, versioned 14-page I-485 question map, including PDF references, DB mapping metadata,
    and plain-language help fields backed by official USCIS Form I-485 source metadata verified on `2026-10-30`
- `GET /cases/{case_id}/i485-ingestion`
  - return saved I-485 page answers, completion summaries, mapped fields, and risk/outside-niche flags
- `POST /cases/{case_id}/i485-ingestion/page`
  - save one I-485 questionnaire page and update the isolated `i485_projection` intake step for explainable case-field mappings
- `POST /cases/{case_id}/i485-ingestion/import-from-case`
  - pull reviewable I-485 answer proposals from confirmed case intake facts, preserve existing user-entered answers by default, and update mapped projection fields
- `POST /cases/{case_id}/i485-ingestion/import-from-upload`
  - pull reviewable answer proposals from the latest confirmed I-485 upload, preserve existing user-entered answers by default, and update mapped projection fields
- `GET /cases/{case_id}/i485-ingestion/form-fill-preview`
  - return the normalized I-485 target payload, missing required answers, risk blockers, outside-niche blockers, low-confidence PDF fields, and generation status for a future PDF fill step
- `POST /cases/{case_id}/i485-ingestion/generate-pdf`
  - write a local review-draft I-485 PDF from saved questionnaire answers using `blank-immigration-documents/i-485.pdf` by default and return the generated path plus mapped/unmapped field counts
- `GET /cases/{case_id}/generated-pdfs/{filename}`
  - download a generated local PDF for that case from `storage/generated/`; filenames must be case-prefixed and remain inside the generated output directory

### Supplemental form ingestion questionnaires

- `GET /content/forms/{form_key}/questionnaire`
  - return the source-dated question map for supported supplemental forms; currently `i130`, `i130a`, `i765`, `i131`, and `i864`
  - supported maps include non-authoritative `plain_language`, `deep_explanation`, and `teaching_source` help fields
  - I-130 and I-130A maps use official USCIS source metadata rather than transcript-backed teaching notes
- `GET /cases/{case_id}/forms/{form_key}/ingestion`
  - return saved page answers, completion summaries, mapped fields, and risk/outside-niche flags for that form
- `POST /cases/{case_id}/forms/{form_key}/ingestion/page`
  - save one supplemental form questionnaire page and update the isolated `{form_key}_projection` intake step for explainable case-field mappings
- `POST /cases/{case_id}/forms/{form_key}/ingestion/import-from-case`
  - pull reviewable answers from the merged case intake and prior form projections, preserving existing user-entered supplemental form answers by default
- `GET /cases/{case_id}/forms/{form_key}/ingestion/form-fill-preview`
  - return the normalized target payload, missing required answers, blockers, low-confidence fields, and generation status for the selected form
- `POST /cases/{case_id}/forms/{form_key}/ingestion/generate-pdf`
  - write a local review-draft PDF using the matching template from `blank-immigration-documents/` by default and return generated path, download URL, and mapped/unmapped field counts

### Packet assembly

- `POST /cases/{case_id}/packet-assembly/generate`
  - generate available form review-draft PDFs, merge them with confirmed uploaded PDFs, write `storage/generated/{case_id}-full-packet.pdf`, and save `storage/generated/{case_id}-full-packet-manifest.json`
  - form fields are flattened into the packet's pages so answers and barcodes print in every PDF viewer, which makes the packet non-editable; generate standalone form PDFs for editing
  - request body:
    - `state_code`: optional U.S. state or territory code used for family-based USCIS lockbox routing
    - `carrier`: `usps` or `private`; private maps to FedEx/UPS/DHL delivery addresses, and any other value returns 422
    - `include_upload_ids`: optional upload ID allowlist; omitted means all confirmed case uploads are considered
    - `include_supporting_evidence`: defaults to `true`; when `false`, uploaded supporting evidence PDFs are excluded so the output can be used as a forms/payment-only print draft
    - `include_generated_forms`: defaults to `true`
    - `allow_incomplete`: defaults to `true` so draft form PDFs can be generated for review
    - `g1450_payment`: optional one-request card payload for generating I-485 packet payment PDFs during assembly; the details are written only into the packet PDF. An expired card, or a number or security code that does not fit the card type, returns 400
    - `g1650_payment`: optional one-request bank payload that generates Form G-1650 payment PDFs instead; a request with both `g1450_payment` and `g1650_payment` is rejected
    - `g1450_selected_checklist_codes`: optional payment checklist-code allowlist for the I-485 packet payment set; an empty list makes a packet without payment forms, and returns 422 when sent with card or bank details
  - generated packet PDFs follow scanner-friendly USCIS mail guidance: I-485-centered payment PDFs appear first when available or generated, then the generated cover letter/table of contents, then G-1145, the I-485 section, the I-864 section, the I-693 medical section, I-765 when applicable, and I-131 when applicable; I-130 and I-130A can now be prepared as review-draft PDFs through form ingestion, but this packet compiler remains I-485-centered and does not yet merge those petition drafts into the assembly output
  - generated packets add plain letter-size section index pages for major form/evidence segments such as I-485, I-864, I-765, and I-131, rather than relying on physical tabs, binders, folders, sticky notes, or other scanner-hostile separators
  - when `i130_filing_status` is `not_filed`, the packet also includes an I-130 section and the `form_i130` payment
  - payment PDF inclusion is limited to the I-485 packet payment set (`form_i485`, `form_i765`, and `form_i131` when applicable/payable, plus `form_i130` for a concurrent filing); G-1450 payment PDFs are generated only when fresh card details are included in the packet assembly request, and a confirmed uploaded `payment_g1450` PDF is accepted as the Payment section when the user brings their own signed Form G-1450; stale previously generated payment PDFs are not auto-merged
  - uploaded files are merged only when they are confirmed, part of the I-485 packet document order from `i-485-complete-package-req.md`, and readable; JPG and PNG uploads print upright on a letter-size page. An uploaded I-485, I-864, I-765, I-131, I-130, or I-130A is used while Lucy is missing required answers for that form (the newest readable copy, if there are several), and is skipped once Lucy can generate a complete one, with a warning either way; shared identity/I-94/photo uploads are included once in the packet rather than repeated under I-765/I-131; unreadable, non-PDF, incomplete, unmapped, and I-130/I-130A petition uploads are returned in `skipped_documents`
  - Form I-765 and Form I-131, generated or uploaded, are left out when `wants_i765` or `wants_i131` is `false`, even with saved answers; when it is unset, a started form is included
  - a form that cannot be generated, for example because its PDF is open in another program, is listed in `skipped_documents` with `source_type` `generated_form` and named in `missing_form_labels`. If the packet file itself is open, the request returns 409 with a message naming the file, as do the single-form and payment-form routes
  - the cover letter uses the separate mailing address when `beneficiary_mailing_same_as_physical` is `false`, and warns about any character its font cannot print
  - response includes the PDF download URL, manifest JSON download URL, total page count, included/skipped document lists, `missing_form_labels`, warnings, and a mailing recommendation when `state_code` matches the USCIS family-based lockbox chart
  - manifest JSON includes generated date, selected location/carrier, total pages, included/skipped document metadata, warnings, mailing recommendation, USCIS lockbox source last-reviewed date, scanner-friendly printing guidance, app verification date, and USCIS mail-assembly guidance sources verified on `2026-05-09`
  - mailing-address content is sourced from the USCIS Lockbox Filing Locations Chart for Certain Family-Based Forms, last reviewed by USCIS on `2026-12-01` and app-verified on `2026-12-31`
- `GET /cases/{case_id}/packet-assembly/manifests/{filename}`
  - download a generated packet manifest JSON for that case from `storage/generated/`; filenames must be case-prefixed and remain inside the generated output directory

### Checklist

- `POST /cases/{case_id}/checklist/generate`
  - regenerate the checklist from current intake
- `GET /cases/{case_id}/checklist`
  - list case checklist items and derived facts
- `PATCH /checklist-items/{item_id}`
  - update manual completion status; for `review_current_fees` and `review_form_editions` it also saves `reviewed_current_fees` or `reviewed_current_form_editions` in the `review_confirmations` intake step, so recalculating the checklist keeps the answer

### Uploads

- `POST /cases/{case_id}/uploads/request`
  - create upload metadata and return a local upload URL
- `POST /uploads/{upload_id}/binary`
  - send the PDF/JPG/JPEG/PNG file; the type is read from the file contents, and anything else, including a locked or damaged PDF, returns 400. The local MVP default limit is `100 MB` per file, and a PDF over 1,000 pages or an image over 110 megapixels also returns 400. A rejected file's upload request is deleted. Long filenames are shortened in `stored_filename`. An upload takes one file, so a second one returns 409
- `POST /uploads/{upload_id}/confirm`
  - finalize metadata such as language, translation flag, and document type; `replace_existing: true` deletes the checklist item's earlier files, and `kept_files` lists any that could not be deleted
  - confirming or deleting an upload refreshes an existing checklist and review
- `GET /cases/{case_id}/uploads`
  - list uploaded files
- `DELETE /uploads/{upload_id}`
  - remove upload metadata and local binary file, and return `kept_files` for any file that could not be deleted

### QA

- `POST /cases/{case_id}/qa/run`
  - run the packet completeness and cross-document consistency check, plus the filing validators for the forms on the checklist
  - validator findings keep their `form_*` codes and carry the form's `checklist_item_code`; `docs/RULES_ENGINE.md` lists which
    ones are included and their severity
- `GET /cases/{case_id}/qa`
  - fetch existing issues and readiness summary, including source-backed mismatch findings
- `GET /cases/{case_id}/readiness`
  - fetch readiness summary only

### Filing validation

- `POST /cases/{case_id}/filing-validation`
  - validate source-of-truth DB records and saved form-questionnaire answers for filing readiness
  - does not change stored QA issues or readiness; `qa/run` applies the findings that belong in Review
  - request body is optional; by default validates `form_i485` and a sponsor preflight for `form_i864`
  - `form_i130` and `form_i130a` can be requested explicitly for partial relationship-petition and spouse-biographic validation
  - `form_i765` can be requested explicitly for partial adjustment-pending `(c)(9)` employment authorization validation
  - `form_i131` can be requested explicitly for partial pending-I-485 advance parole validation, including tracked photo-ID, I-94/status, passport-photo, and I-485-basis evidence checks
  - `form_g1145` can be requested explicitly for optional e-notification contact validation
  - optional `form_codes` narrows or expands the requested form list
  - default I-130/I-130A template paths are auto-detected from `blank-immigration-documents/` when present
  - response includes per-form issue counts, missing required field alerts, source metadata with verification dates,
    blank-PDF template coverage, source-dated I-130/I-130A core question-map versions, first-pass I-130/I-130A
    PDF fill-payload metadata, cross-form and uploaded-form extraction mismatch findings, assumptions, and a
    roadmap for validators that are planned but not implemented yet
- `GET /content/filing-validation`
  - return validator capabilities, default validation scope, supported form codes, per-form implementation status,
    source metadata, default blank PDF paths, detected blank-PDF field counts, page counts, and file hashes

### Payment form generation

- `GET /cases/{case_id}/g1450/payment-options`
  - return applicable checklist-backed Form G-1450 payment options, including paper-fee amount, source URL,
    source edition, verification date, whether the fee is payable, and whether the local G-1450 template exists
- `POST /cases/{case_id}/g1650/generate`
  - generate one local Form G-1650 PDF for each selected applicable payable checklist form using one-request bank
    details (`account_ownership`, `account_type`, `account_holder_name`, `business_name`, `bank_name`, `routing_number`,
    `account_number`). Amounts are whole dollars because the form preprints `.00`, the signature stays blank, and
    invalid routing numbers return 400. Bank details are not stored in case records or audit logs, but they are printed
    on the generated PDFs in `storage/generated/`. Source verified 2026-10-30: https://www.uscis.gov/g-1650
- `POST /cases/{case_id}/g1450/generate`
  - generate one local Form G-1450 PDF for each selected applicable payable checklist form using a one-request
    credit-card payload rather than a saved JSON file
  - applicant/petitioner/requestor name is derived from case intake per payment form: I-485, I-765, and I-131
    use the beneficiary; I-130 uses the petitioner; the signature line is left blank for the required signature
    before mailing, based on USCIS G-1450 instructions verified on 2026-05-09 at
    https://www.uscis.gov/sites/default/files/document/forms/g-1450instr.pdf
  - optional `selected_checklist_codes` narrows generation to selected payment forms; omitted means all applicable
    payment forms from the generated checklist
  - card payload is not stored as an intake step or upload; audit logging records only selected form codes,
    generated/skipped counts, and total authorized amount
  - response includes generated PDF paths, local download URLs, skipped zero-fee forms, total authorized amount,
    and the source-dated payment note

### Developer inspection

- `GET /cases/{case_id}/debug`
  - local-development case snapshot with case metadata, people, marriage, intake steps, merged intake,
    checklist items, uploads and extracted fields, I-485 ingestion state, I-485 fill preview, QA issues,
    and recent audit logs

### Content

- `GET /content/countries/{country_code}`
  - country-specific civil document guidance
- `GET /content/explanations`
  - disclaimers, severity help, and escalation guidance
- `GET /content/uscis-requirements`
  - USCIS-source-backed form metadata, accepted editions, official links, and tracked per-form initial-evidence requirements
- `GET /content/fees`
  - seeded fee-reference payload
- `GET /content/form-editions`
  - seeded form-edition payload

## Notes

- The upload workflow intentionally mimics a future signed-URL architecture while staying local for MVP development.
- Upload metadata may satisfy more than one checklist code when one document legitimately covers multiple requirements, such as a combined `I-130`/`I-130A` packet or a translated civil record that also satisfies translation certification.
- The QA layer now cross-references extracted fields from core uploads, prioritizing authoritative forms by field so shared facts such as names, marriage dates, status details, and current addresses can be compared across the packet.
- QA also compares selected saved intake facts against uploaded document fields and flags likely incomplete five-year address history when a recent current-address start date is present without prior address history.
- The frontend now combines `/cases/{case_id}/checklist`, `/cases/{case_id}/uploads`, and `/content/uscis-requirements` to render form-by-form packet milestones.
- Fee and form-edition endpoints are seed content only and should be wired to admin-maintained official references before production use.
- I-485 ingestion answers are stored as namespaced intake steps rather than first-class tables in the MVP. The projection step maps fields with explicit question-level `db_path` metadata and enriches equivalent field-name variants for smart defaults, such as current-address city/state/ZIP, arrival place/city/state, SSN, and biographic fields.
- I-485 question maps include `plain_language`, `deep_explanation`, and `teaching_source` metadata for UI help. The helper copy is a plain-English explanation tied to official USCIS Form I-485 sources, and it does not replace applicant review of the current USCIS instructions.
- I-485 repeatable sections such as prior addresses and five-year employment/school/unemployment history are returned with structured `entry_fields`, `form_entry_limit`, and Part 14 overflow metadata so the UI can collect reviewable entries instead of freeform text blobs.
- I-485 PDF imports store answer provenance per question so extracted values can be reviewed before relying on them for form-fill behavior.
- I-485 PDF generation writes local review drafts to `storage/generated/`; incomplete or unmapped answers remain review warnings and should not be treated as filing-ready output.
- Filing validation is non-persistent in the MVP: it reads current DB records, source-dated content, saved I-485 answers,
  and blank PDF field names, then returns structured issues without replacing the packet QA readiness score.
- I-765, I-131, and I-864 supplemental ingestion reuse the isolated-answer pattern and write local review drafts to `storage/generated/` from editable templates in `blank-immigration-documents/`.
- I-130 and I-130A now use the same supplemental ingestion route family when the prescreen says the spouse petition has not been filed yet.
- G-1450 generation can be run from the UI or local CLI. The UI path sends card details for the generation request only and reuses the same backend fee/checklist logic as the JSON-based CLI path.
