"""``zeocore doctor``: one local, read-only check per line, each naming its fix."""

from __future__ import annotations

import ast
import inspect
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from zeo_core.cli import doctor
from zeo_core.cli.__main__ import main, run
from zeo_core.cli.catalogue import ENTRIES

_original_extras = doctor._extras


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A ready machine: the github extra is present."""
    monkeypatch.setattr(doctor, "_extras", lambda: _original_extras(lambda name: None))


def _doctor(
    *args: str, capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    status, answer = doctor.doctor(list(args), b"", out=seen.append)
    assert all(line["event"] == "check" for line in seen)
    assert [line["check"] for line in seen] == [c["check"] for c in answer["checks"]]
    assert capsys.readouterr().out == ""
    return status, answer


def _by_name(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {check["check"]: check for check in answer["checks"]}


def test_a_ready_machine_passes_every_check(
    machine: None, capsys: pytest.CaptureFixture[str]
) -> None:
    status, answer = _doctor(capsys=capsys)
    assert status == 0
    assert answer["ok"] is True
    assert answer["outcome"] == "ready"
    assert answer["failing"] == []
    assert list(_by_name(answer)) == ["python", "extra:github"]
    assert all("next" not in check for check in answer["checks"])


def test_a_missing_extra_names_the_install(
    machine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def load(name: str) -> None:
        raise ModuleNotFoundError("no requests", name="requests")

    monkeypatch.setattr(doctor, "_extras", lambda: _original_extras(load))
    status, answer = _doctor(capsys=capsys)
    assert (status, answer["failing"]) == (20, ["extra:github"])
    assert _by_name(answer)["extra:github"]["next"] == "pip install 'zeocore[github]'"


def test_an_import_error_inside_zeocore_is_not_an_extra_problem() -> None:
    def load(name: str) -> None:
        raise ModuleNotFoundError("zeocore bug", name="zeo_core.cli.nowhere")

    with pytest.raises(ModuleNotFoundError):
        doctor._extras(load)


def test_python_below_the_floor_fails_and_names_the_install(
    machine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "version_info", (3, 11, 0, "final", 0))
    status, answer = _doctor(capsys=capsys)
    assert (status, answer["failing"]) == (20, ["python"])
    assert _by_name(answer)["python"]["next"] == "uv tool install --python 3.12 zeocore"


def test_the_python_floor_is_the_packages(machine: None) -> None:
    pyproject = tomllib.loads(
        (Path(__file__).parents[2] / "pyproject.toml").read_text("utf-8")
    )
    assert pyproject["project"]["requires-python"] == (
        ">=" + ".".join(str(part) for part in doctor.PYTHON_FLOOR)
    )


def test_every_failing_check_names_a_next_command(
    machine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def load(name: str) -> None:
        raise ModuleNotFoundError("no requests", name="requests")

    monkeypatch.setattr(sys, "version_info", (3, 11, 0, "final", 0))
    monkeypatch.setattr(doctor, "_extras", lambda: _original_extras(load))
    status, answer = _doctor(capsys=capsys)
    assert status == 20
    failing = [check for check in answer["checks"] if not check["ok"]]
    assert len(failing) == 2
    assert all(check["next"] for check in failing)


def test_it_runs_through_the_dispatcher_and_names_its_schema(
    machine: None, capsys: pytest.CaptureFixture[str]
) -> None:
    status, answer = run(["doctor"], lambda: b"")
    assert status == 0
    assert answer["schema"] == "zeocore.doctor/v1"
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert {event["check"] for event in events} == {"python", "extra:github"}
    assert all(event["event"] == "check" for event in events)


def test_the_catalogue_arguments_match_the_parser() -> None:
    entry = next(e for e in ENTRIES if e.name == "doctor")
    tree = ast.parse(inspect.getsource(doctor.doctor))
    declared = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_argument"
        and isinstance(node.args[0], ast.Constant)
    }
    assert {a.name for a in entry.arguments} == declared
    assert entry.stdin is None


def test_a_flag_it_does_not_have_is_invalid_input_not_a_diagnosis(
    machine: None, capsys: pytest.CaptureFixture[str]
) -> None:
    status, answer = doctor.doctor(["--profile", "work"], b"", out=lambda _: None)
    assert status == 2
    assert answer["ok"] is False
    assert capsys.readouterr().out == ""


def test_only_the_extras_own_packages_are_called_a_missing_extra(
    machine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def load(name: str) -> None:
        raise ModuleNotFoundError("no httpx", name="httpx")

    monkeypatch.setattr(doctor, "_extras", lambda: _original_extras(load))
    _, answer = _doctor(capsys=capsys)
    check = _by_name(answer)["extra:github"]
    assert check["next"] == "uv tool install --reinstall zeocore"
    assert "github" not in check["next"]


def test_a_real_import_failure_names_the_extra_when_its_package_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "fake_release_module.py").write_text("import requests\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sys.modules, "requests", None)
    monkeypatch.setattr(
        doctor,
        "EXTRAS",
        (("release", "fake_release_module", "github", ("requests",)),),
    )
    check = _original_extras()[0]
    assert check["ok"] is False
    assert check["next"] == "pip install 'zeocore[github]'"


def test_a_plain_import_error_is_an_internal_error_with_no_detail(
    machine: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def load(name: str) -> None:
        raise ImportError("cannot import name secret-detail")

    monkeypatch.setattr(doctor, "_extras", lambda: _original_extras(load))
    with pytest.raises(SystemExit) as stopped:
        main(["doctor"])
    assert stopped.value.code == 1
    out = capsys.readouterr().out
    last = json.loads(out.splitlines()[-1])
    assert (last["ok"], last["outcome"]) == (False, "internal")
    assert "secret-detail" not in out
