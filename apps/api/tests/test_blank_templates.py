from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
from uuid import uuid4

from pdf_form_assertions import pdf_field_values
from pypdf import PdfReader
import pytest

from app.services import pdf_fields
from app.services.family_pdf import generate_g1145_pdf
from app.services.pdf_fields import read_blank_template, template_field_names

TEMPLATE_DIR = Path("blank-immigration-documents")


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    monkeypatch.setattr(pdf_fields, "_templates", type(pdf_fields._templates)())


def test_a_template_is_parsed_once_until_its_file_changes(tmp_path):
    path = tmp_path / "form.pdf"
    shutil.copyfile(TEMPLATE_DIR / "g-1145.pdf", path)
    first = read_blank_template(path)

    assert read_blank_template(path) is first
    assert first.field_names == template_field_names(PdfReader(path))

    shutil.copyfile(TEMPLATE_DIR / "g-1450.pdf", path)
    replaced = read_blank_template(path)

    assert replaced is not first
    assert replaced.field_names == template_field_names(PdfReader(TEMPLATE_DIR / "g-1450.pdf"))


def test_the_cache_keeps_only_the_most_recent_templates(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_fields, "MAX_CACHED_TEMPLATES", 2)
    paths = [tmp_path / f"{index}.pdf" for index in range(3)]
    for path in paths:
        shutil.copyfile(TEMPLATE_DIR / "g-1145.pdf", path)
        read_blank_template(path)

    assert [key[0].name for key in pdf_fields._templates] == ["1.pdf", "2.pdf"]


def test_forms_filled_at_the_same_time_keep_their_own_answers(tmp_path):
    def fill(index: int) -> tuple[int, Path]:
        values = {"beneficiary_first_name": f"Person{index}", "beneficiary_last_name": f"Family{index}"}
        return index, generate_g1145_pdf(case_id=uuid4(), values=values, output_dir=tmp_path).output_path

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fill, range(18)))

    for index, path in results:
        written = {value for values in pdf_field_values(path).values() for value in values}
        assert {value for value in written if value.startswith(("Person", "Family"))} == {f"Person{index}", f"Family{index}"}
    # Filling a copy must leave the shared template as it was.
    path = TEMPLATE_DIR / "g-1145.pdf"
    shared, fresh = read_blank_template(path).reader.get_fields(), PdfReader(path).get_fields()
    assert {name: field.get("/V") for name, field in shared.items()} == {name: field.get("/V") for name, field in fresh.items()}
