"""``zeo_core.integrations.boot`` must import first in a fresh interpreter."""

from __future__ import annotations

import subprocess
import sys

import pytest

_BOOT_FIRST = (
    "from zeo_core.integrations.boot import get_global_registry, load_integrations;"
    "import zeo_core.integrations.core as c;"
    "assert c.load_integrations is load_integrations;"
    "assert c.get_global_registry is get_global_registry"
)


@pytest.mark.parametrize(
    "code",
    [
        _BOOT_FIRST,
        "from zeo_core.integrations.core import get_global_registry, load_integrations",
        "import zeo_core.integrations.core as c; c.get_global_registry",
    ],
)
def test_the_boot_api_imports_in_any_order(code: str) -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_an_unknown_name_is_still_an_attribute_error() -> None:
    import zeo_core.integrations.core as core

    with pytest.raises(AttributeError):
        core.not_a_real_name  # noqa: B018
