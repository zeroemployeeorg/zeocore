"""``zeocore``: zeocore's contracts for callers that don't import Python."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from zeo_core import __version__
from zeo_core.cli import SCHEMAS
from zeo_core.cli.__main__ import COMMANDS, main, run
from zeo_core.cli.schemas import JSON_SCHEMA_DIALECT, rendered_file

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "contracts" / "zeocore-v1"


def _no_stdin() -> bytes:
    raise AssertionError("this command must not read stdin")


def _call(*argv: str, stdin: bytes | None = None) -> tuple[int, dict[str, object]]:
    return run(argv, (lambda: stdin) if stdin is not None else _no_stdin)


def test_the_command_is_installed_as_zeocore() -> None:
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts["zeocore"] == "zeo_core.cli.__main__:main"


def test_version_names_the_release_and_the_protocol() -> None:
    assert _call("version") == (
        0,
        {
            "schema": "zeocore.version/v1",
            "ok": True,
            "zeocore": __version__,
            "cli_protocol": "1",
            "commands": sorted(COMMANDS),
        },
    )


@pytest.mark.parametrize(
    "argv",
    [(), ("nope",), ("version", "x"), ("schema",), ("schema", "nope"), ("validate",)],
)
def test_an_unusable_command_exits_2(argv: tuple[str, ...]) -> None:
    status, answer = _call(*argv, stdin=b"{}")
    assert status == 2
    assert answer["ok"] is False
    assert answer["outcome"] == "invalid_request"


def test_schema_list_is_every_stable_name() -> None:
    assert _call("schema", "list") == (
        0,
        {"schema": "zeocore.schema/v1", "ok": True, "schemas": sorted(SCHEMAS)},
    )


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_each_schema_is_2020_12_with_a_stable_id(name: str) -> None:
    status, schema = _call("schema", name)
    assert status == 0
    assert schema["$schema"] == JSON_SCHEMA_DIALECT
    assert schema["$id"] == (
        f"https://zeocore.zeo.ac/contracts/zeocore-v1/{name}.schema.json"
    )


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_the_committed_schema_file_matches_the_model(name: str) -> None:
    # On drift, regenerate: for each name, write rendered_file(name) to
    # contracts/zeocore-v1/<name>.schema.json, and review the diff as a
    # contract change.
    path = COMMITTED / f"{name}.schema.json"
    assert path.read_text() == rendered_file(name), f"{path.name} drifted"


def test_no_committed_schema_is_unnamed() -> None:
    assert sorted(path.name for path in COMMITTED.glob("*.schema.json")) == sorted(
        f"{name}.schema.json" for name in SCHEMAS
    )


def test_validate_answers_the_normalized_value() -> None:
    status, answer = _call(
        "validate",
        "hosted.operation-request",
        stdin=json.dumps(
            {
                "connection_id": "con_google_12345678",
                "operation_id": "google.drive.file.download",
                "arguments": {"file_id": "f"},
                "idempotency_key": "k",
            }
        ).encode(),
    )
    assert status == 0
    assert answer["ok"] is True
    value = answer["value"]
    assert isinstance(value, dict)
    # Optional fields added in later minor contracts come back as null.
    assert {key: item for key, item in value.items() if item is not None} == {
        "connection_id": "con_google_12345678",
        "operation_id": "google.drive.file.download",
        "arguments": {"file_id": "f"},
        "idempotency_key": "k",
    }


def test_a_value_that_does_not_match_is_held_and_never_echoes_input() -> None:
    canary = "secret-value-canary-1234"
    status, answer = _call(
        "validate",
        "connections.normalized-error",
        stdin=json.dumps({"code": canary, "message": "m", canary: canary}).encode(),
    )
    assert status == 20
    assert answer["outcome"] == "invalid"
    assert {"loc": ["code"], "type": "enum"} in answer["errors"]  # type: ignore[operator]
    # Not even as a key: an undeclared key shows as "*".
    assert canary not in json.dumps(answer)
    assert {"loc": ["*"], "type": "extra_forbidden"} in answer["errors"]  # type: ignore[operator]


def test_validation_errors_carry_only_loc_and_type() -> None:
    _, answer = _call(
        "validate",
        "connections.normalized-error",
        stdin=b'{"code": "not-a-code", "message": "hidden message text"}',
    )
    for error in answer["errors"]:  # type: ignore[attr-defined]
        assert set(error) == {"loc", "type"}
    assert "not-a-code" not in json.dumps(answer)
    assert "hidden message text" not in json.dumps(answer)


@pytest.mark.parametrize(
    "stdin",
    [b"", b"not json", b'{"a": 1, "a": 2}', b'{"a": NaN}', b"[" * 2000 + b"]" * 2000],
)
def test_input_must_be_strict_json(stdin: bytes) -> None:
    for argv in (("digest",), ("validate", "revolut.account")):
        status, answer = _call(*argv, stdin=stdin)
        assert status == 2, argv
        assert answer["outcome"] == "invalid_request"


def test_oversized_input_is_refused() -> None:
    status, _ = _call("digest", stdin=b'"' + b"x" * (1024 * 1024) + b'"')
    assert status == 2


def test_digest_is_the_rfc_8785_canonical_sha256() -> None:
    canonical = b'{"a":[1,2],"b":"\xc3\xa9"}'
    expected = "sha256:" + hashlib.sha256(canonical).hexdigest()
    for raw in (b'{"b": "\\u00e9", "a": [1, 2]}', b'{"a":[1,2],"b":"\xc3\xa9"}'):
        assert _call("digest", stdin=raw) == (
            0,
            {"schema": "zeocore.digest/v1", "ok": True, "sha256": expected},
        )


def test_the_exit_family_is_the_youtube_publish_family() -> None:
    from zeo_core.cli import __main__ as cli
    from zeo_core.integrations.google.youtube import publish

    assert (cli.EXIT_DONE, cli.EXIT_INVALID) == (
        publish.EXIT_DONE,
        publish.EXIT_INVALID,
    )
    assert (cli.EXIT_APPROVAL, cli.EXIT_WAIT, cli.EXIT_HELD) == (
        publish.EXIT_APPROVAL,
        publish.EXIT_WAIT,
        publish.EXIT_HELD,
    )
    assert (cli.EXIT_NOT_PAIRED, cli.EXIT_AMBIGUOUS) == (12, 13)


def test_main_writes_exactly_one_json_line_and_exits_with_the_status(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exited:
        main(["schema", "list"])
    assert exited.value.code == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    result = json.loads(out)
    assert result["schemas"] == sorted(SCHEMAS)
    assert "event" not in result
    with pytest.raises(SystemExit) as exited:
        main(["nope"])
    assert exited.value.code == 2


def test_keys_inside_free_form_objects_are_redacted_and_fields_kept() -> None:
    status, answer = _call(
        "validate",
        "hosted.operation-request",
        stdin=json.dumps(
            {
                "connection_id": "con_google_12345678",
                "operation_id": "google.drive.file.download",
                "arguments": {"patient-name-canary": {}},
                "idempotency_key": "",
            }
        ).encode(),
    )
    assert status == 20
    assert "patient-name-canary" not in json.dumps(answer)
    assert {"loc": ["idempotency_key"], "type": "string_too_short"} in answer["errors"]  # type: ignore[operator]


def test_an_internal_error_still_answers_one_line(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from zeo_core.cli import __main__ as cli

    def broken(args: object, stdin: bytes) -> object:
        raise RuntimeError("detail that could quote input: secret-canary")

    monkeypatch.setitem(cli.COMMANDS, "version", broken)
    with pytest.raises(SystemExit) as exited:
        main(["version"])
    assert exited.value.code == 1
    out = capsys.readouterr().out
    answer = json.loads(out)
    assert {key: answer[key] for key in ("ok", "outcome", "schema")} == {
        "ok": False,
        "outcome": "internal",
        "schema": "zeocore.internal/v1",
    }
    assert "ZEOCORE_DEBUG=1" in answer["message"]
    assert "secret-canary" not in out


def test_stdin_is_read_only_one_byte_past_the_limit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from zeo_core.adapters.runtime_host.canonical import MAX_BYTES

    asked: list[int] = []

    class Stdin:
        class buffer:  # noqa: N801
            @staticmethod
            def read(size: int = -1) -> bytes:
                asked.append(size)
                return b"x" * (size if size > 0 else 10 * MAX_BYTES)

    monkeypatch.setattr("sys.stdin", Stdin)
    with pytest.raises(SystemExit) as exited:
        main(["digest"])
    assert asked == [MAX_BYTES + 1]
    assert exited.value.code == 2
    capsys.readouterr()


# Modules only an extra installs. A plain `pip install zeocore` has none of
# them, and 0.15.0's command crashed at start-up for want of two of them.
_EXTRA_ONLY = ("requests", "jsonschema", "cryptography", "jwt")
_PLAIN_INSTALL = f"""
import importlib.abc, io, sys
class Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {_EXTRA_ONLY!r}:
            raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)
        return None
sys.meta_path.insert(0, Refuse())
from zeo_core.cli.__main__ import main
sys.stdin = io.TextIOWrapper(io.BytesIO(sys.argv[1].encode()))
main(sys.argv[2:])
"""


@pytest.mark.parametrize(
    "argv,stdin,status,outcome",
    [
        (["version"], "", 0, None),
        (["digest"], '{"a": 1}', 0, None),
        (["schema", "list"], "", 0, None),
        (["release", "pypi", "plan"], "{}", 20, "extra_missing"),
    ],
)
def test_the_command_runs_on_a_plain_install(
    argv: list[str], stdin: str, status: int, outcome: str | None
) -> None:
    result = subprocess.run(  # noqa: S603 - fixed interpreter and script
        [sys.executable, "-c", _PLAIN_INSTALL, stdin, *argv],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == status, result.stderr
    answer = json.loads(result.stdout.splitlines()[-1])
    assert answer.get("outcome") == outcome
    if outcome is None:
        assert answer["ok"] is True


def test_the_canonical_digest_is_a_base_dependency() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "rfc8785==0.1.4" in project["dependencies"]


_UI_CARD = (
    Path(__file__).parent.parent
    / "test_contracts"
    / "fixtures"
    / "ui_result_card"
    / "valid-labels-card.json"
)


def test_validate_takes_the_ui_result_wire_tag_and_the_registered_name() -> None:
    raw = _UI_CARD.read_bytes()
    for name in ("zeo.ui-result/v1", "ui.result-card"):
        status, answer = _call("validate", name, stdin=raw)
        assert status == 0
        assert answer["value"] == json.loads(raw)
        assert json.loads(raw)["schema"] == "zeo.ui-result/v1"


def test_validate_ui_result_refuses_with_held_and_never_echoes_input() -> None:
    doc = json.loads(_UI_CARD.read_bytes())
    doc["components"][0]["kind"] = "table"
    doc["leaked_SECRET_key"] = 1
    status, answer = _call(
        "validate", "zeo.ui-result/v1", stdin=json.dumps(doc).encode()
    )
    assert status == 20
    assert answer["outcome"] == "invalid"
    assert "SECRET" not in json.dumps(answer)
    status, answer = _call("validate", "zeo.ui-result/v1", stdin=b'{"a":1,"a":2}')
    assert status == 20
    assert answer["errors"] == [{"loc": [], "type": "duplicate_key"}]


def test_schema_takes_the_ui_result_wire_tag() -> None:
    status, answer = _call("schema", "zeo.ui-result/v1")
    assert status == 0
    assert str(answer["$id"]).endswith("/ui.result-card.schema.json")
    assert '"const": "zeo.ui-result/v1"' in json.dumps(answer)
