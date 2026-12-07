"""``zeocore doctor``: is this machine ready to use the command? (ZEOCORE-SOW-31 rule 6)

One local, read-only pass that answers what an agent otherwise finds out by
failing: the Python floor and the extras each command needs. It makes no
network call, writes nothing and never prints a token, a path or a value from
the environment. A check that fails names the exact next command, and ``who``
when someone other than the caller must act.

Each check is an event line (``{"event": "check", ...}``); the result is last
and carries the same checks, so one line is enough for a caller that doesn't
stream. Exit 0 when every check passes, 20 when any fails (for doctor, 20 means
"not ready"). Checks
print as they finish, so a slow one doesn't hide the others.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Sequence
from typing import Any, Final

from .protocol import (
    EXIT_DONE,
    EXIT_HELD,
    Answer,
    Arguments,
    ArgumentsError,
    Emit,
    emit,
    invalid,
)

#: The Python the package supports; a test holds it to ``requires-python``.
PYTHON_FLOOR: Final = (3, 12)
#: The commands that need an extra: the command, the module it loads, the extra
#: and the third-party packages that extra installs.
EXTRAS: Final = (("release", "zeo_core.cli.release", "github", ("requests",)),)

Check = dict[str, Any]


def _check(
    name: str,
    ok: bool,  # noqa: FBT001
    message: str,
    *,
    next_command: str | None = None,
    who: str | None = None,
    **detail: Any,  # noqa: ANN401 -- small JSON facts: never a secret
) -> Check:
    check: Check = {"check": name, "ok": ok, "message": message, **detail}
    if not ok and next_command is not None:
        check["next"] = next_command
    if not ok and who is not None:
        check["who"] = who
    return check


def _python() -> Check:
    version = ".".join(str(part) for part in sys.version_info[:3])
    floor = ".".join(str(part) for part in PYTHON_FLOOR)
    ok = sys.version_info >= PYTHON_FLOOR
    return _check(
        "python",
        ok,
        f"Python {version}" + ("" if ok else f" is below the floor, {floor}"),
        next_command=f"uv tool install --python {floor} zeocore",
        python=version,
        floor=floor,
    )


def _extras(load: Callable[[str], object] = importlib.import_module) -> list[Check]:
    """One check per command that needs an extra, by loading what it loads."""
    checks: list[Check] = []
    for command, module, extra, packages in EXTRAS:
        try:
            load(module)
        except ModuleNotFoundError as error:
            name = error.name or ""
            if name.startswith("zeo_core"):
                raise
            if name.split(".")[0] in packages:
                checks.append(
                    _check(
                        f"extra:{extra}",
                        False,
                        f"zeocore {command} needs the {extra} extra",
                        next_command=f"pip install 'zeocore[{extra}]'",
                        command=command,
                    )
                )
            else:
                checks.append(
                    _check(
                        f"extra:{extra}",
                        False,
                        f"zeocore {command} can't load: a package it needs is missing",
                        next_command="uv tool install --reinstall zeocore",
                        command=command,
                    )
                )
        else:
            checks.append(
                _check(
                    f"extra:{extra}",
                    True,
                    f"zeocore {command} has the {extra} extra",
                    command=command,
                )
            )
    return checks


def doctor(args: Sequence[str], _stdin: bytes, *, out: Emit = emit) -> Answer:
    parser = Arguments("zeocore doctor")
    checks: list[Check] = []

    def report(*found: Check) -> None:
        for check in found:
            checks.append(check)
            out({"event": "check", **check})

    try:
        parser.parse_args(list(args))
        report(_python())
        report(*_extras())
    except ArgumentsError as error:
        return invalid(str(error))
    failing = [check["check"] for check in checks if not check["ok"]]
    return (EXIT_HELD if failing else EXIT_DONE), {
        "ok": not failing,
        "outcome": "not_ready" if failing else "ready",
        "failing": failing,
        "checks": checks,
    }
