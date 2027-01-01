from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlmodel import SQLModel, create_engine

from app.cli import generate_g1450, seed_packet_scenarios
from app.core.config import settings
from app.services.case_removal import delete_payment_files


@pytest.fixture
def written_paths(tmp_path, monkeypatch):
    """Points the command at an empty database and writes a marker instead of a PDF."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'app.db').as_posix()}")
    monkeypatch.setattr(generate_g1450, "engine", engine)
    monkeypatch.setattr(generate_g1450, "create_db_and_tables", lambda: SQLModel.metadata.create_all(engine))
    paths = []

    def write_marker(*, card_json_path, template_path, output_path, amount_override):
        output_path.write_bytes(b"card form")
        paths.append(output_path)
        return SimpleNamespace(
            output_path=output_path,
            authorized_amount=amount_override,
            template_path=template_path,
            source_json_path=card_json_path,
        )

    monkeypatch.setattr(generate_g1450, "generate_g1450_pdf", write_marker)
    return paths


def test_single_card_form_with_an_output_path_needs_no_case(tmp_path, monkeypatch, capsys, written_paths):
    output = tmp_path / "out.pdf"
    monkeypatch.setattr("sys.argv", ["generate_g1450", "--single", "--output", str(output), "--amount", "675.00"])

    generate_g1450.main()

    assert written_paths == [output]
    assert json.loads(capsys.readouterr().out)["case_id"] is None


def test_delete_payment_files_finds_the_default_single_card_form(tmp_path, monkeypatch, written_paths):
    case_id = uuid4()
    monkeypatch.setattr(settings, "generated_dir", tmp_path)
    monkeypatch.setattr(generate_g1450, "_resolve_case_id", lambda _raw: case_id)
    monkeypatch.setattr("sys.argv", ["generate_g1450", "--single", "--output-dir", str(tmp_path)])

    generate_g1450.main()

    assert delete_payment_files(case_id) == (1, [])
    assert not written_paths[0].exists()


def test_unknown_scenario_name_is_rejected(capsys):
    with pytest.raises(SystemExit):
        seed_packet_scenarios.build_parser().parse_args(["--only", "tx-workonly"])

    assert "tx-workonly" in capsys.readouterr().err
