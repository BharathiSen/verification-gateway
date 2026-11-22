"""Stage 0 smoke test: every package imports without Mininet or network access."""
import importlib

import pytest

PACKAGES = ["network", "telemetry", "agent", "gate", "controller"]


@pytest.mark.parametrize("name", PACKAGES)
def test_package_imports(name):
    assert importlib.import_module(name) is not None
