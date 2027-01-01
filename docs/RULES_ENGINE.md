# Rules Engine

## Purpose

The Phase 1 rules layer powers two workflows:

- checklist generation
- packet QA and readiness scoring

## Inputs

- merged intake state
- happy-path prescreen answers and their branch projection, aligned to the MVP path in `branching-logic.md`
  and including single-answer gates, multi-select risk screens, and grouped answer blocks
- isolated I-485 questionnaire answers and their `i485_projection` intake step
- isolated I-130, I-130A, I-765, I-131, and I-864 questionnaire answers and their `{form_key}_projection` intake steps
- derived case facts
- upload metadata
- extracted document fields from supported packet uploads
- checklist completion state

## Implementation pattern

The backend rules layer now uses small ordered rule engines instead of placing workflow policy directly
inside route or service functions.

- `apps/api/app/services/rules/core.py` defines the shared `Rule`, `RuleResult`, and `RuleEngine`
  primitives.
- `apps/api/app/services/rules/case_facts.py` derives normalized workflow, I-130 branch, optional-form,
  evidence-readiness, and escalation facts from merged intake.
- `apps/api/app/services/rules/prescreen.py` owns prescreen question visibility, branch elimination,
  included forms, next steps, and happy-path status rules.
- `apps/api/app/services/rules/checklist.py` turns checklist templates plus derived facts into explicit
  checklist decisions: applicability, progress status, upload counts, form grouping, and USCIS requirement
  metadata.
- `apps/api/app/services/rules/qa.py` runs QA checks in a stable order so source-backed mismatch rules can
  establish trusted comparison sources before fallback upload-quality rules run.
- `apps/api/app/services/rules/questionnaire.py` evaluates source-dated form questionnaires, including
  required-answer counts, mapped source-of-truth fields, risk flags, page summaries, and readiness labels for
  I-485 and supplemental form ingestion.
- `apps/api/app/services/filing_validation.py` holds the form-validator registry used by the filing-validation
  API. The form-specific validators live in `apps/api/app/services/filing_validators/`, one module per form or
  form family.

The route/service modules still coordinate persistence, transactions, and API response shape. Workflow truth
should continue moving into rule classes or source-dated content rather than being duplicated in JSX or route
handlers.

## Current fact derivation

The API derives stable booleans from intake data, including:

- petitioner U.S. citizenship
- spouse already in the U.S.
- lawful entry flag
- concurrent filing eligibility
- whether Form I-130 has not been filed yet or was already filed
- whether the saved I-130 branch should pause for review because the petition was denied, revoked,
  withdrawn, or unknown
- wants `I-765`
- wants `I-131`
- translation need
- identity, address, entry details, relationship evidence signals, sponsor support snapshot, public-charge
  readiness, and review flags projected from the guided prescreen when the user answers those screens
- employment-income flag
- escalation triggers such as criminal history or prior denials

## Checklist generation

Checklist templates live in `apps/api/app/content/checklist_rules.py`.

Each template defines:

- code
- category
- label
- owner role
- description
- why-needed content
- what-to-save-now content
- default applicability
- required fact flags

The generator:

1. merges intake state
2. derives case facts
3. evaluates applicability for every template
4. preserves or updates completion state
5. updates upload counts and checklist metadata
6. attaches form-packet relationships so the UI can show which checklist items support which USCIS forms

The checklist now chooses the family-petition branch from `i130_filing_status`:

- `not_filed`: Forms I-130 and I-130A remain applicable so the user can prepare them in Lucy.
- `pending` or `approved`: I-130/I-130A draft tasks are eliminated and receipt/approval evidence becomes applicable.
- `denied_revoked_withdrawn` or `unknown`: the prescreen marks the branch for review before generated
  document actions should be trusted.

Entry branching follows the same MVP boundary:

- normal visa admission continues without a branch flag
- ESTA/VWP or parole can continue but stays visible as a review-suggested flag
- entered without inspection, crewman/transit, or unknown entry creates a critical review flag

The I-485 packet checklist also tracks W-2/1099 support and utility/household bill evidence so packet
assembly can follow `i-485-complete-package-req.md` without silently merging unrelated uploads. When the
I-130 is already pending, the receipt notice stays required and core relationship evidence uploads
(`marriage_certificate`, `photos_together`, `joint_bank_statement`, and `joint_lease`) are grouped under
the I-485 packet so users can add updated bona fide-marriage evidence without preparing a duplicate I-130.

## Packet assembly

The printable packet compiler follows the local order reference in `i-485-complete-package-req.md`
and scanner-friendly USCIS mail guidance:
I-485 packet payments first when present, then the generated cover letter/table of contents, G-1145,
I-485 evidence, I-864 evidence, I-693, I-765, and I-131. Payment PDFs can be generated from the G-1450 service during packet assembly, or supplied as confirmed `payment_g1450` uploads when the user
brings their own signed Form G-1450. I-130 and I-130A petition materials are skipped for the
pending-I-130 path and reported in the manifest instead of being silently merged.
When `i130_filing_status` is `not_filed`, the packet is a concurrent filing: it adds the Form I-130 fee to the payment
set and ends with an I-130 section holding Forms I-130 and I-130A, petitioner and beneficiary photos, citizenship proof,
the marriage certificate, prior-marriage records, and the single copy of bona fide marriage evidence. USCIS sets no
order between Forms I-130 and I-485, so section placement follows `i-485-complete-package-req.md`. Photos and civil
documents repeat because each filing needs its own copy. A blank status keeps the I-485-only packet and adds a warning.
Mailing guidance carries `LOCKBOX_ADDRESS_NOTE` (checked 2026-12-31): USCIS moved family-based filings on Dec. 1, 2026 and accepts prior locations only through a Jan. 4, 2027 postmark.
`npm run check:uscis` compares
the family-based chart's states and addresses with the stored table on every run, so a change under an unchanged date is caught.
A freshly generated payment form replaces any uploaded payment PDF, which is reported as skipped so fees are not paid twice.
Bank-account payment uses the same flow through Form G-1650, with one payment form per payable filing and one payment
method per packet (verified 2026-10-30, https://www.uscis.gov/g-1650). The `payment_g1450` checklist code is kept for
stored cases and now covers either form. Previously generated G-1450 and G-1650 PDFs are not auto-merged because stale payment PDFs can contain outdated
applicant/requestor data.
When packet assembly is run with `include_supporting_evidence=false`, uploaded supporting evidence is
excluded from the merged PDF so the user can print a forms/payment-only draft while preserving the
uploaded evidence records on the case.
The generated PDF uses plain letter-size section index pages for major form/evidence segments instead
of physical tabs, binders, folders, sticky notes, or other separators that can slow scanning.

## QA checks

The QA pass currently flags:

- missing required checklist items
- missing translation support for non-English uploads
- higher-risk intake answers that should trigger legal escalation
- source-prioritized mismatches across uploaded forms and civil records for shared facts such as names, marriage dates, admission details, and current addresses
- mismatches between saved intake facts and uploaded document fields for names, date of birth, country
  of birth, immigration status, I-94 number, and current address
- likely missing prior-address history when a recent current address is detected but no prior address section is found in the extracted form text
- likely missing prior-address history when intake says the current address started less than five
  years ago and neither intake nor uploaded forms include prior address history
- I-485 questionnaire answers that indicate the case is outside the standard first-marriage,
  U.S.-citizen-spouse niche or that raise potentially serious inadmissibility/legal-review concerns
- I-485 ingestion flags are surfaced in packet QA so the main readiness score cannot ignore blocking
  I-485 risk answers or important outside-niche answers
- I-130, I-130A, I-765, I-131, and I-864 answers: once a form is started, its missing required answers block readiness and its
  risk flags become QA issues
- I-130 and I-130A use the same isolated supplemental-form pattern when the prescreen branch says the spouse
  petition has not been filed yet
- Smart defaults use the backend intake projection plus direct field aliases for repeated facts across I-130,
  I-130A, I-485, I-765, and I-131, such as current address variants, last-arrival place versus city/state,
  SSN wording, and reusable biographic fields
- The I-485 projection lists the current spouse (recorded under the petitioner's name) as each person's I-130
  Spouse 1, and the beneficiary's prior spouse as I-130 Spouse 2 when there is exactly one prior marriage
- `beneficiary_current_*` facts are the physical address only. The mailing address has its own facts,
  `beneficiary_mailing_*`, and `beneficiary_mailing_same_as_physical` says whether the two are the same. Forms I-485, I-765,
  and I-131 read and write both. A case that names one address uses it for both unless an answer says they differ, and an
  address declared different is never filled from the other one. Cases saved earlier are read the same way.
- When a newer answer gives a different street, the rest of the older address is dropped with it
- The newest correction wins across forms. Saving a page again does not make its unchanged answers new, and answers filled in
  automatically never replace one the case already has. Forms I-765, I-131, and I-130A read saved I-485 answers only for
  facts the case lacks.
- `first_marriage_for_both` is derived only when nobody answered it: true when both spouses' counts are 1, false when either is
  above 1. One spouse's count alone never answers it for both.
- "Entered legally" alone never picks a prescreen entry choice or an I-485 arrival type
- Form I-864 Part 6, Item 15 asks whether the sponsor filed a return for each of the three most recent tax years (edition
  08/24/26 of the form, read 2027-01-01). Lucy once asked only about the latest year: a No saved then still counts, and a
  Yes is asked again.
- Form I-864 dependents, prior sponsorships, and combined-income counts are never prefilled. Domicile is prefilled only for a
  citizen whose home address is in the United States, and "same as mailing" follows the sponsor's own two addresses.
- A form that already has its own street for an address keeps the rest of that address as saved: blank unit,
  city, state, ZIP, and country answers are not filled from case facts, so a mailing PO Box never takes the
  apartment number of a physical address
- fallback name mismatches when upload metadata conflicts with intake data and no stronger uploaded source of truth is available
- unsigned-form flags when upload metadata marks a form as unsigned
- missing user confirmation for current fee and form-edition review
- filing validator findings that the checks above do not already cover, described next

### Filing validator findings in QA

`apps/api/app/services/rules/filing_review.py` runs last. It runs the validators for the forms on the checklist, with their
default blank PDFs, and turns selected findings into QA issues. Each issue keeps the validator's code and carries the form's
checklist code, so Review links to the form.

| Finding | QA severity | Notes |
| --- | --- | --- |
| `form_i864_income_below_i864p_guideline` | `important` or `recommended` | See below |
| `form_i864_household_size_invalid`, `form_i864_income_invalid` | `blocking` | Zero income is valid |
| `form_i864_sponsor_state_not_confirmed` | `recommended` | Only when the income passes one region's guideline and not another's |
| `form_i130_petitioner_not_us_citizen_standard_path`, `form_i130_adjustment_path_not_confirmed` | `blocking` | Checked even when Form I-130 is not on the checklist. Skipped when a form answer already raised the same flag |
| `form_i130_class_of_admission_not_offered` | `important` | The form's dropdown is left blank |
| `*_five_year_address_history_missing` | `blocking` | Once per case, only for a started form. Replaces `intake_address_history_missing` |
| `*_source_of_truth_mismatch`, `*_cross_form_mismatch` | `important` | Once per fact, for the facts in `COMPARED_FACTS` |
| `*_state_country_mismatch` | `important` | Once per state and country pair |
| `*_uploaded_document_mismatch` | `important` | Marriage date and A-Number only. QA already compares the other extracted facts |
| `form_i485_low_confidence_answers` | `important` | One issue that counts every `*_low_confidence` finding |
| `form_g1145_email_invalid`, `form_g1145_mobile_phone_incomplete` | `recommended` | Form G-1145 is optional |

Left out on purpose:

- Already reported by QA: `*_missing_required` answers and evidence, questionnaire and prescreen flags, fee review, pay stubs,
  and the missing I-485 behind Forms I-765 and I-131.
- Not a problem in a valid case: the prior-marriage scope findings fire on cases Lucy supports through the prior-marriage checklist item.
- Nothing the user can fix in Review: `*_template_unavailable` and `*_template_field_mismatch`. Print packet reports a form it
  cannot generate.

When the packet uses an uploaded copy of a form, findings about the copy Lucy would print are skipped: missing address history,
low-confidence answers, the class of admission dropdown, and unusable I-864 values. Findings about the case's facts stay.

**Low income.** The income finding is never `blocking`, because blocking issues lock Print packet and a joint sponsor can
resolve it. Lucy has no place to record a joint sponsor, so a blocking issue would lock those users out for good. As
`important`, it keeps the case from reading `Ready to print and assemble`, and the user can acknowledge it in Review and
continue. It drops to `recommended`, with a reminder about proof, when the Form I-864 answers show another way to qualify:

- total assets (`i864_total_assets`) of at least three times the gap for a U.S. citizen's spouse, or five times otherwise
- a household income (`i864_household_income`) that meets the guideline, with at least one person counted in
  `i864_household_members_combining_income_count`. Without that count, the household income may only repeat an old answer.

An active-duty sponsor (`spouse_us_military`) is compared with the 100% column. The household size comes from Form I-864 or the
prescreen. I-485 Item 57 has its own fact, `public_charge_household_size`, because it may count fewer people. Sources, verified 2026-12-31:
https://www.uscis.gov/i-864p and https://www.uscis.gov/sites/default/files/document/forms/i-864instr.pdf (edition 08/24/26).

The same fact written another way (`CA` and `California`, `A-123` and `123`) does not count as a conflict.

## Filing validation extension API

The filing validation API is a form-level preflight layer for source-of-truth DB records and saved form answers.
Packet QA reuses it, as described above, but calling the endpoint does not change stored QA:

- `POST /cases/{case_id}/filing-validation` runs without deleting or rewriting `qa_issues`
- `form_i485` validation uses the source-dated I-485 questionnaire map, saved answer provenance, and blank PDF
  field names from `blank-immigration-documents/i-485.pdf`
- `form_i485` currently flags missing required answers, risk/outside-niche answers, low-confidence extracted
  answers, blank-template field mismatches, unmapped answered required fields, five-year address-history gaps,
  and mismatches between I-485 answers and the merged case source of truth
- The I-485 question map models repeatable prior-address and five-year employment/school/unemployment history
  as structured entry lists with on-form capacity metadata and Part 14 overflow review guidance; the PDF draft
  maps the first employment-history entry to Part 4 Item 7 and continuation entries to Part 14 draft fields.
- The I-485 question map follows the 09/18/26 edition (verified 2026-10-30, https://www.uscis.gov/i-485). Item 57 is a
  written family status, drafted from marital status and household size when left blank. Item 63 asks about any
  means-tested public benefit, and a yes makes the Item 64 benefit table required. Answers saved to the prior
  `received_cash_benefits`, `received_long_term_institutionalization`, and `public_charge_benefit_details` questions
  are retained but never carried over, so existing cases show Item 63 as missing until it is answered. Text too long
  for a form field moves to Part 14, and text that does not fit in Part 14 is reported as an unmapped answer.
- Each Part 9 yes/no question answers exactly one form item (`apps/api/tests/test_i485_form_mapping.py` matches every
  question's item number against the template's own field wording). Answers saved to the earlier combined questions, such
  as `human_trafficking` or `weapons_training_or_violence`, are retained but never carried over, because a combined "no"
  would attest to items the applicant was not asked. Existing cases show the individual items as missing until answered.
- The class of admission and I-94 number are required unless the applicant entered without admission or parole.
- On Forms I-765 and I-864, a physical address declared different from the mailing one is required, and so is the Social Security
  number on Form I-765 when SSA issued a card.
- The form's follow-ups are required only when they apply: Items 29, 35.b, 40, 20, 21, 75 and 84, other dates of birth and
  A-Numbers, grade completed, children, prior marriages, and organizations.
- Part 3 ticks one box from `i485_i864_exemption`. Other names, other dates of birth, other A-Numbers, prior marriages,
  children, and organizations are structured `entry_list` answers that fill their form rows. An entry that is extra or too
  long moves whole to Part 14, and free text saved before these were structured is copied to Part 14 unchanged.
  `criminal_explanations` is filed in Part 14 against Items 22-41.
- If Part 14 cannot hold prior addresses, employment history, or these lists, the answer is reported as unmapped instead of
  being dropped. Text fields too long for their box are named in the generation warnings on I-485, I-130, I-130A, I-765,
  I-131, I-864, and G-1145.
- I-765 Items 2-4 and I-131 Part 2 Item 2 take other names as "Family name, Given name Middle name", one per line. Lines
  without a comma go to the additional information section as written, since the family name cannot be identified.
- The I-131 map follows the 04/22/26 edition (verified 2026-12-31, https://www.uscis.gov/i-131). Contact details moved to Part 9
  and additional information to Part 12. The instructions ask for a travel explanation only when Form I-131 is filed separately from Form I-485,
  so that checklist item is recommended rather than required.
- I-131 Part 1 Item 13 (refugee status) is a required question, because the form asks every applicant. Lucy never proposes an
  answer, so an I-131 finished before the question existed reads as incomplete until it is answered. A yes is flagged as outside
  the standard case (`i131_refugee_status`), like a non-I-485 application type.
- I-131 Part 2 Item 2 birth dates are one per line, in the order of the other names. The question is optional because most
  applicants have no other names. A name with no readable date leaves its box blank, and more dates than names leaves them all
  blank. Either way an `important` `i131_box_left_blank` flag and a generation warning name the names affected. Names past the
  three rows go to Part 12 Items 3-5 with their dates. Lucy never copies the current birth date.
- The same flag and warning cover optional I-131 boxes left blank: height, weight, daytime phone, a physical address that differs
  from the mailing one, and the date and disposition of a prior travel document. `services/i131.py` lists them. Generation also
  warns about a blank Social Security number (the instructions say to write N/A), a blank I-94 expiration date, and parts
  Lucy has no questions for: replacement details, interpreter, preparer, and additional information.
- The I-131 race question takes one answer. When the I-485 lists that race with others, every listed race is ticked. Part 7 Items
  2-3 wrap to the box, and an answer longer than its four lines is named in the generation warnings.
- I-130A employment history fills Employer 1 and 2 when structured and otherwise goes to Part 7. The more specific current
  employer answers win over the history's first row.
- A critical prescreen flag, such as a denied Form I-130, is a blocking QA issue and is named in packet warnings, and the I-485 and
  I-130 validators report it as blocking, so a case cannot read as ready while prescreen is blocked. Saving a blocked prescreen reruns QA so the stored label updates at once.
- Saving prescreen answers or an I-485 or supplemental form page rebuilds an existing checklist, keeping completion statuses, except that an item
  which starts to apply loses its old "not applicable" status, so an answer such as a prior marriage adds its evidence item without a manual rebuild. Cases with no checklist yet are left alone.
  Once a case has been reviewed, the same saves, form imports, and upload changes also rerun QA (`refresh_case_review`).
- Missing required I-485 answers are a blocking QA issue, so a case with a started I-485 cannot read as ready to print.
- `choose_form_sources` in `form_readiness.py` decides for both QA and the packet whether each form is generated or taken from an
  upload. A form counts as done when every required answer is saved or a readable uploaded copy will be used in its place, so a case can be ready without uploading the forms Lucy generates.
- Other names entered on the I-485 are shared through intake and proposed to the I-765 and I-131 as one name per line.
- `value_is_answered` in `apps/api/app/services/case_facts.py` is the one definition of an answered value. False and 0 are
  answers. Blank strings and lists or dicts holding only blanks are not, so a cleared form control does not block a proposal.
- Free text saved on a list entry before it was structured is shown on the entry and prints in Part 14, on every I-485 list.
  It does not keep the entry's structured fields off the form, and it does not put "See Part 14" in the next row, because only
  a whole entry moved to Part 14 gets that pointer. If Part 14 cannot hold the note, the row still prints and the question is
  reported as unmapped.
- I-485 Part 1 Items 12 and 14 print the class label for a recognized class, including spaced forms such as `B 2`. A description
  too long for the 20-character box collapses to its class. A shorter answer such as `F-1 OPT` keeps its wording.
- The class of admission list follows the DHS I-94 admissions table (read 2027-01-01,
  https://ohss.dhs.gov/topics/immigration/yearbook/2022/NIsupptable1). Questions marked `allow_other` also take a typed value, and
  date questions with an `alternate_value` also take `D/S`, which prints as typed.
- I-130 Part 4 Item 21.a is a dropdown that accepts only the codes in `I130_CLASS_OF_ADMISSION_CODES`, read from the blank form.
  An answer with no matching option, such as `TN` (the form offers `TN1` and `TN2`), is left blank with a generation warning and
  a `form_i130_class_of_admission_not_offered` validation issue. Lucy does not guess the option.
- A history entry supplies current-employer details only when it names the current employer. With no current employer answer,
  it supplies them only when it is the single open entry, and then it supplies the name too. On the I-130A the current employer
  takes the first row, other jobs keep their rows or continue in Part 7, and an answered unit is not replaced by the history's.
- The I-130A, I-765, and I-131 validators read facts from saved I-485 answers when intake lacks them, as import and generation
  do. Facts already in intake are kept, so cross-form mismatch checks still compare them with the I-485.
- The I-130, I-130A, I-131, and I-485 validators add an `important` issue when an answer pairs a U.S. state with a foreign
  country. It asks for review rather than blocking, since a foreign province can share a state's abbreviation.
- I-130A Part 3 prints the I-485's most recent foreign employer or school. I-130 Part 3 biographics and Part 5, Item 1 are
  required answers on the I-130. Language statements on the I-130, I-130A, I-765, and I-864 stay blank for each signer to
  tick by hand, and packet warnings say so.
- Not yet on the generated forms: I-485 Parts 11-12 interpreter and preparer details.
- `form_i130` is supported as a partial validator for petitioner citizenship, core relationship facts,
  first-marriage scope, adjustment-of-status path selection, tracked citizenship/marriage supporting evidence,
  and source-dated core question metadata; blank I-130 PDFs are auto-detected from `blank-immigration-documents/`
  when present, with first-pass PDF fill-payload coverage for core mapped facts and cross-form mismatch checks
  against saved I-485 answers and extracted uploaded I-130 values
- `form_i130a` is supported as a partial validator for beneficiary biographic facts, current address,
  five-year address history, employment history, simple first-marriage scope, and source-dated core question
  metadata; blank I-130A PDFs are auto-detected from `blank-immigration-documents/` when present, with first-pass
  PDF fill-payload coverage for core mapped facts and cross-form mismatch checks against saved I-485 answers and
  extracted uploaded I-130/I-130A values
- `form_i864` currently performs a sponsor preflight for identity, address, household size, employment,
  annual income, source-dated I-864P threshold comparison, and required tax evidence, backed by USCIS
  requirement metadata and USCIS Form I-864P content (2026 guidelines) verified on 2026-12-31
- `form_g1145` is supported as an optional validator for e-notification name, email, and mobile phone fields,
  using the local blank G-1145 PDF for field-count inspection
- `form_i765` is supported as an optional partial validator for the adjustment-pending `(c)(9)` path, checking
  core beneficiary identity/travel facts, current address, tracked I-94/passport evidence, and I-485 basis presence
- `form_i131` is supported as an optional partial validator for the pending-I-485 advance parole path, checking
  core beneficiary identity/admission facts, proposed travel facts, tracked passport-photo, official photo-ID,
  and I-94/status evidence, I-485 basis presence, and first-pass PDF field-map coverage
- unsupported requested forms return structured roadmap issues instead of silently passing

## Upload linking

Uploads are no longer assumed to satisfy only one checklist item.

- A combined `I-130` packet can satisfy both `form_i130` and `form_i130a` when the supplemental spouse section is detected in the same PDF.
- A translated birth-certificate upload can satisfy both `beneficiary_birth_certificate` and `translation_certification`.
- The UI uses these linked codes to build per-form packet milestones and clearer “what is still missing” summaries.

## Readiness scoring

The score is intentionally conservative and non-legal:

- starts from required completion percentage
- subtracts weighted penalties for blocking, important, and recommended issues
- maps to `Not ready`, `Almost ready`, `Ready for final review`, or `Ready to print and assemble`
- reaches `Ready to print and assemble` only with no open issues; one `important` issue caps it at `Ready for final review`

### Review and print gates in the web UI

The web app adds gates on top of the score. They read existing backend data (checklist statuses, uploads, QA issues,
prescreen completion, and each form's `missing_required_count` from its fill preview) and do not change the score.

- Review lists one row per task: blocking QA issues, prescreen flags, empty required form answers, unticked required
  checklist items, required evidence with no file, and items ticked done with no file. Blocking rows (QA blocking issues,
  empty required answers, unticked required items) lock the way to Print packet. Important rows need an
  acknowledgement. Forms the review already lists, or whose uploaded copy it accepted, are not listed again from the fill
  preview. With no checklist yet, Review says there is nothing to review instead of reporting all clear.
- Print packet will not assemble until the prescreen is finished, because the fee list follows the checklist, which
  follows the prescreen. A full packet with required or ticked evidence missing needs a "paper copies" confirmation.
  Fees due with no payment form, or a payable fee unticked, need a confirmation that the user will include their own
  signed payment.
- Print packet repeats the case's open QA issue count, since the step bar can reach it without passing through Review.

## Production follow-ups

- move rules into YAML or DB-managed content
- plug OCR extraction into `uploaded_documents.extracted_fields`
- add admin editing, versioning, and audit views
- add a reviewed regeneration workflow for I-485 question maps when USCIS publishes a new form edition
- support joint sponsors, and flag a missing Form I-864A when a household member's income is used
- when final review starts, save the validation results with the source versions and blank PDF hashes they used, and keep notes on how issues were resolved
- when USCIS replaces a blank PDF, record its edition, page count, and hash, and compare its field names with the old template
