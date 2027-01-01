"""Field filling, address, and warning helpers shared by every USCIS PDF generator."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
import re
import textwrap
from threading import Lock
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, TextStringObject

from app.services.case_facts import value_is_answered

PART14_ADDITIONAL_INFO_FIELDS = {
    "P14_Line2_AdditionalInfo[0]",
    "P14_Line3_AdditionalInfo[0]",
    "P14_Line4_AdditionalInfo[0]",
    "P14_Line5_AdditionalInfo[0]",
}


PART14_ADDITIONAL_INFO_DA = "/CourierNewPS-BoldMT 7.00 Tf 0 g"


US_STATE_NAME_TO_CODE = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "armed forces americas": "AA",
    "armed forces europe": "AE",
    "armed forces pacific": "AP",
    "american samoa": "AS",
    "federated states of micronesia": "FM",
    "guam": "GU",
    "marshall islands": "MH",
    "northern mariana islands": "MP",
    "puerto rico": "PR",
    "palau": "PW",
    "u s virgin islands": "VI",
    "us virgin islands": "VI",
    "virgin islands": "VI",
}


US_STATE_CODES = set(US_STATE_NAME_TO_CODE.values())


def as_pdf_date(value: Any) -> str:
    """Returns a date as MM/DD/YYYY, or the text unchanged if it cannot be parsed."""
    raw = str(value).strip()
    if not raw:
        return ""
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%m/%d/%Y")
        except ValueError:
            continue
    return raw


def number_for_pdf(question_id: str, value: Any, phone_box_length: int = 10) -> str | None:
    """Returns an SSN, A-Number, or phone answer as its digits, or None for other questions.

    The result is "" when the digits cannot be right for the box, so the answer is reported instead of cut.
    """
    is_ssn = question_id.endswith(("_ssn", "_social_security_number"))
    is_a_number = question_id.endswith("_a_number")
    if not is_ssn and not is_a_number and not question_id.endswith("_phone"):
        return None
    raw = str(value).strip()
    digits = "".join(character for character in raw if character.isdigit())
    if not digits:
        # The I-131 instructions ask for "N/A" when there is no Social Security number.
        return raw
    if is_ssn:
        return digits if len(digits) == 9 else ""
    if is_a_number:
        return digits if len(digits) <= 9 else ""
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) <= phone_box_length else ""


def weight_digits(value: Any) -> str:
    """Returns a weight in pounds as the forms' three digits, or "" when it is not a printable number."""
    try:
        pounds = Decimal(str(value).strip()).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return f"{pounds:03}" if 1 <= pounds <= 999 else ""
    except InvalidOperation:
        return ""


def split_family_first_name(text: str) -> tuple[str, str, str] | None:
    """Splits "Family, Given Middle" into its parts, or returns None for a name in any other form."""
    # Which word is the family name cannot be guessed, so a name without a comma is not split.
    family, separator, rest = text.partition(",")
    if not separator or not family.strip() or not rest.strip():
        return None
    given, _, middle = rest.strip().partition(" ")
    return " ".join(family.split()), given, " ".join(middle.split())


def normalize_us_state(value: Any) -> str:
    """Returns a two-letter state code, or the text unchanged if it is not a US state."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    upper = raw.upper()
    if upper in US_STATE_CODES:
        return upper
    normalized = " ".join(
        raw.lower().replace(".", " ").replace(",", " ").replace("-", " ").split()
    )
    return US_STATE_NAME_TO_CODE.get(normalized, raw)


UNIT_KINDS = {"apt": "apt", "apartment": "apt", "ste": "ste", "suite": "ste", "fl": "flr", "flr": "flr", "floor": "flr"}


def _unit_kind_and_number(value: Any) -> tuple[str, str]:
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    first, _, after_first = raw.partition(" ")
    before_last, _, last = raw.rpartition(" ")
    # The unit word can lead or follow: "Flr 3" or "3rd Floor".
    for word, number in ((first, after_first), (last, before_last)):
        kind = UNIT_KINDS.get(word.lower().rstrip("."))
        if kind:
            return kind, number.strip()
    return "apt", raw


def add_unit_fields(
    *,
    text_values: dict[str, str],
    checkbox_values: dict[str, str],
    value: Any,
    apt_field: str,
    ste_field: str,
    flr_field: str,
    number_field: str,
) -> None:
    """Fills the number and checks the box for an apartment, suite, or floor answer."""
    unit_kind, unit_number = _unit_kind_and_number(value)
    if not unit_kind:
        return
    text_values[number_field] = unit_number
    if unit_kind == "apt":
        checkbox_values[apt_field] = "/ APT "
    elif unit_kind == "ste":
        checkbox_values[ste_field] = "/ STE "
    elif unit_kind == "flr":
        checkbox_values[flr_field] = "/ FLR "


def join_entry_address(entry: dict[str, Any]) -> str:
    """Returns an entry's address as one line of text."""
    entry = normalized_address_for_pdf(entry)
    parts = [
        entry.get("line1"),
        entry.get("line2"),
        entry.get("city"),
        entry.get("state") or entry.get("province"),
        entry.get("zip") or entry.get("postal_code"),
        entry.get("country"),
    ]
    return ", ".join(str(part).strip() for part in parts if value_is_answered(part))


def address_continuation_text(entry: dict[str, Any], entry_index: int) -> str:
    """Returns a prior address as one line for a continuation page."""
    # One run of text per address: a field per line would fill a whole box with one address.
    dates = [
        f"{key} {as_pdf_date(entry[key])}" for key in ("from", "to") if value_is_answered(entry.get(key))
    ]
    return f"Prior address {entry_index}: {join_entry_address(entry)}" + (f"; {' '.join(dates)}" if dates else "")


def employment_entries_from_value(value: Any) -> list[dict[str, Any]]:
    """Returns an employer answer as entries, including one saved as a single entry or plain text."""
    if isinstance(value, list):
        return [entry for entry in value if isinstance(entry, dict) and value_is_answered(entry)]
    if isinstance(value, dict) and value_is_answered(value):
        return [value]
    if value_is_answered(value):
        return [{"name": value}]
    return []


def entry_is_repeated(entry: dict[str, Any], others: list[dict[str, Any]]) -> bool:
    """Returns whether another entry already holds every answer in this one."""
    answered = {key: value for key, value in entry.items() if value_is_answered(value)}
    return any(all(other.get(key) == value for key, value in answered.items()) for other in others)


def employment_continuation_line(entry: dict[str, Any]) -> str:
    """Returns a job as one line for a continuation page."""
    dates = " - ".join(as_pdf_date(entry[key]) for key in ("from", "to") if value_is_answered(entry.get(key)))
    pieces = [
        str(entry.get("name", "")).strip(),
        str(entry.get("occupation", "")).strip(),
        dates,
        join_entry_address(entry),
    ]
    if value_is_answered(entry.get("financial_support")):
        pieces.append(f"support: {str(entry['financial_support']).strip()}")
    if value_is_answered(entry.get("notes")):
        pieces.append(str(entry["notes"]).strip())
    return " | ".join(piece for piece in pieces if piece)


US_COUNTRY_NAMES = {
    "united states",
    "united states of america",
    "usa",
    "us",
    "u s",
    "u s a",
    "america",
}


def _normalized_country_key(value: Any) -> str:
    return " ".join(str(value or "").lower().replace(".", " ").replace(",", " ").split())


def is_us_country(value: Any) -> bool:
    """Returns whether a country answer names the United States."""
    return _normalized_country_key(value) in US_COUNTRY_NAMES


def _looks_foreign_address(value: dict[str, Any]) -> bool:
    country = value.get("country")
    if value_is_answered(country):
        return not is_us_country(country)
    return any(value_is_answered(value.get(key)) for key in ("province", "postal_code"))


def normalized_address_for_pdf(
    value: dict[str, Any],
    *,
    force_foreign: bool = False,
) -> dict[str, Any]:
    """Returns a copy of an address with US and foreign fields in the form's expected boxes."""
    normalized = dict(value)
    is_foreign = force_foreign or _looks_foreign_address(normalized)
    if is_foreign:
        state = normalized.get("state")
        if not value_is_answered(normalized.get("province")) and value_is_answered(state):
            state_text = str(state).strip()
            if state_text.upper() not in US_STATE_CODES:
                normalized["province"] = state_text
        if not value_is_answered(normalized.get("postal_code")):
            normalized["postal_code"] = normalized.get("zip")
        normalized["state"] = ""
        normalized["zip"] = ""
    return normalized


def entry_has_content(entry: dict[str, Any]) -> bool:
    """Returns whether a list entry holds an answer. A false checkbox alone does not count."""
    # A false checkbox alone is only the form control's default, not an answer.
    return any(value_is_answered(value) and not isinstance(value, bool) for value in entry.values())


def without_notes(entry: dict[str, Any]) -> dict[str, Any]:
    """Returns a copy of a list entry without its free-text note."""
    return {key: value for key, value in entry.items() if key != "notes"}


def template_field_names(reader: PdfReader) -> set[str]:
    """Returns the names of every form field in a blank PDF."""
    names: set[str] = set()
    for full_name, field in (reader.get_fields() or {}).items():
        names.add(str(full_name))
        field_name = field.get("/T")
        if field_name:
            names.add(str(field_name))
    return names


@dataclass(frozen=True)
class BlankTemplate:
    """A parsed blank PDF. It is shared between requests, so read it or clone it, but never change it."""

    reader: PdfReader
    field_names: frozenset[str]


# Parsing a template costs several times more than copying a parsed one. This holds every USCIS form Lucy fills.
MAX_CACHED_TEMPLATES = 12
_templates: OrderedDict[tuple[Path, int, int], BlankTemplate] = OrderedDict()
_templates_lock = Lock()


def read_blank_template(template_path: Path) -> BlankTemplate:
    """Returns a parsed blank PDF, reusing the last parse until the file changes."""
    stat = template_path.stat()
    key = (template_path.resolve(), stat.st_mtime_ns, stat.st_size)
    with _templates_lock:
        template = _templates.get(key)
        if template is None:
            reader = PdfReader(template_path)
            template = BlankTemplate(reader, frozenset(template_field_names(reader)))
            try:
                # pypdf parses lazily from one file position, which threads cannot share. Copying loads everything now.
                PdfWriter(clone_from=reader)
            except ValueError:
                # Generators repair these templates in place, so each caller needs its own.
                return template
            _templates[key] = template
            if len(_templates) > MAX_CACHED_TEMPLATES:
                _templates.popitem(last=False)
        _templates.move_to_end(key)
        return template


def pdf_writer_from_reader(reader: PdfReader) -> PdfWriter:
    """Returns a writable copy of a PDF, repairing a template that pypdf cannot clone as it is."""
    try:
        return PdfWriter(clone_from=reader)
    except ValueError:
        root = reader.trailer.get("/Root", {})
        if hasattr(root, "pop"):
            root.pop(NameObject("/Metadata"), None)
        try:
            return PdfWriter(clone_from=reader)
        except ValueError:
            writer = PdfWriter()
            for page in reader.pages:
                writer.add_page(page)
            acroform = root.get("/AcroForm") if hasattr(root, "get") else None
            if acroform:
                writer._root_object.update({NameObject("/AcroForm"): acroform})
            return writer


def annotation_full_name(annotation: Any) -> str | None:
    """Returns a field widget's name, including its parent names."""
    parts: list[str] = []
    current = annotation
    while current:
        field_name = current.get("/T")
        if field_name:
            parts.append(str(field_name))
        parent = current.get("/Parent")
        if not parent:
            break
        current = parent.get_object()
    if not parts:
        return None
    return ".".join(reversed(parts))


def set_text_values(writer: PdfWriter, values: dict[str, str]) -> None:
    """Writes text answers into the matching form fields."""
    for page in writer.pages:
        page_values = {}
        for annotation_ref in page.get("/Annots", []) or []:
            annotation = annotation_ref.get_object()
            field_name = annotation.get("/T")
            full_name = annotation_full_name(annotation)
            selected_name = full_name if full_name in values else None
            if selected_name is None and field_name and str(field_name) in values:
                selected_name = str(field_name)
            if selected_name and field_name:
                if selected_name in PART14_ADDITIONAL_INFO_FIELDS:
                    annotation.update({NameObject("/DA"): TextStringObject(PART14_ADDITIONAL_INFO_DA)})
                page_values[str(field_name)] = values[selected_name]
        if page_values:
            writer.update_page_form_field_values(page, page_values, auto_regenerate=False)


def defined_appearance(annotation: Any, requested: str) -> NameObject:
    """Returns the widget's spelling of a requested checkbox state."""
    # USCIS templates spell unit states inconsistently ("/ APT ", "/APT ", "/STE"), even within one form.
    # A state the widget does not define does not print, so match on the state's letters.
    appearance = annotation.get("/AP")
    normal = appearance.get_object().get("/N") if appearance else None
    if normal is None or requested in normal.get_object():
        return NameObject(requested)
    wanted = requested.replace("/", "").strip()
    for state in normal.get_object():
        if state.replace("/", "").strip() == wanted:
            return NameObject(state)
    return NameObject(requested)


def set_checkbox_values(writer: PdfWriter, values: dict[str, str]) -> None:
    """Checks the requested checkboxes using each template's own state names."""
    for page in writer.pages:
        for annotation_ref in page.get("/Annots", []) or []:
            annotation = annotation_ref.get_object()
            field_name = annotation.get("/T")
            if not field_name:
                continue
            full_name = annotation_full_name(annotation)
            selected_name = full_name if full_name in values else str(field_name)
            if selected_name not in values:
                continue
            appearance = defined_appearance(annotation, values[selected_name])
            annotation.update(
                {
                    NameObject("/V"): appearance,
                    NameObject("/AS"): appearance,
                }
            )


def fill_continuation_slots(
    *,
    text_values: dict[str, str],
    slots: tuple[tuple[str, str, str, str], ...],
    page_number: str,
    part_number: str,
    item_number: str,
    text: str,
    wrap_width: int,
    max_lines: int,
) -> list[str] | None:
    """Writes text to a form's additional-information slots; None means it does not fit and nothing was written."""
    # Saved appearances do not wrap on their own, so line breaks must be in the value.
    lines = [wrapped for line in text.splitlines() for wrapped in textwrap.wrap(line, width=wrap_width) or [""]]
    chunks = ["\n".join(lines[index : index + max_lines]) for index in range(0, len(lines), max_lines)]
    open_slots = [slot for slot in slots if slot[3] not in text_values]
    if len(chunks) > len(open_slots):
        return None
    fields: list[str] = []
    for chunk, (page_field, part_field, item_field, info_field) in zip(chunks, open_slots, strict=False):
        text_values[page_field] = page_number
        text_values[part_field] = part_number
        text_values[item_field] = item_number
        text_values[info_field] = chunk
        fields.extend([page_field, part_field, item_field, info_field])
    return fields


FIELD_MULTILINE_FLAG = 1 << 12


def overlong_field_names(reader: PdfReader, text_values: dict[str, str]) -> list[str]:
    """Fields wider than their box; a printed form clips the overflow. `field_length_warning` covers template limits."""
    overlong: set[str] = set()
    for page in reader.pages:
        for annotation_ref in page.get("/Annots", []) or []:
            annotation = annotation_ref.get_object()
            field_name = str(annotation.get("/T") or "")
            value = text_values.get(field_name) or text_values.get(annotation_full_name(annotation) or "")
            if not value:
                continue
            font_size = re.search(r"([\d.]+)\s+Tf", str(annotation.get("/DA") or ""))
            if (
                annotation.get("/MaxLen") is not None
                or int(annotation.get("/Ff") or 0) & FIELD_MULTILINE_FLAG
                or not font_size
                or not float(font_size.group(1))
            ):
                continue
            left, _, right, _ = (float(number) for number in annotation["/Rect"])
            # Template fields use Courier, whose characters are 0.6 em wide.
            if len(value) > int((right - left - 4) / (0.6 * float(font_size.group(1)))):
                overlong.add(field_name)
    return sorted(overlong)


OVERLONG_WARNING = "Longer than the form's box allows and may print cut off. Check the printed page, and shorten these or use the additional information section: "


def field_length_warning(reader: PdfReader, values: dict[str, str]) -> list[str]:
    """Returns warnings for values longer than their field allows."""
    too_long: dict[str, str] = {}
    for page in reader.pages:
        for annotation_ref in page.get("/Annots", []) or []:
            annotation = annotation_ref.get_object()
            field_name = annotation.get("/T")
            max_length = annotation.get("/MaxLen")
            if not field_name or max_length is None:
                continue
            full_name = annotation_full_name(annotation)
            value = values.get(full_name) if full_name in values else values.get(str(field_name))
            if value is not None and len(value) > int(max_length):
                too_long[str(field_name)] = f"{value!r} ({len(value)} characters, the form allows {int(max_length)})"
    if not too_long:
        return []
    return ["These answers may be cut off when printed: " + "; ".join(too_long.values()) + "."]


def unprintable_character_warning(writer: PdfWriter) -> list[str]:
    """Returns warnings for characters the form's font cannot print."""
    # The form fonts cannot draw every character: the field keeps "Łukasz" but prints "?ukasz".
    unprintable: set[str] = set()
    for page in writer.pages:
        for annotation_ref in page.get("/Annots", []) or []:
            annotation = annotation_ref.get_object()
            value = annotation.get("/V")
            normal_appearance = (annotation.get("/AP") or {}).get("/N")
            if not isinstance(value, str) or value.isascii() or normal_appearance is None:
                continue
            stream = normal_appearance.get_object()
            if hasattr(stream, "get_data") and stream.get_data().count(b"?") > value.count("?"):
                unprintable.add(value)
    if not unprintable:
        return []
    return [
        "These answers contain characters the form cannot print and will show a question mark: "
        + "; ".join(sorted(unprintable))
        + ". Enter them as they should appear on the filing, using the Latin spelling on the passport where one is shown."
    ]


def use_saved_appearances(writer: PdfWriter) -> None:
    """Keeps PDF viewers from redrawing fields, which would break the form's barcode."""
    # Viewers that redraw fields print the form's PDF417 barcode as plain text, which scanners cannot read.
    writer.set_need_appearances_writer(False)
