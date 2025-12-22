# SPDX-FileCopyrightText: 2025 ChipFlow
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Pytest configuration and fixtures for VADistiller tests."""

import shutil
import subprocess
from pathlib import Path

import pytest


# Path to the tests directory
TESTS_DIR = Path(__file__).parent
FIXTURES_DIR = TESTS_DIR / "fixtures"


@pytest.fixture(scope="session")
def ltspice_lib_path() -> Path:
    """Path to the ltspice-lib submodule."""
    path = FIXTURES_DIR / "ltspice-lib"
    if not path.exists():
        pytest.skip("ltspice-lib submodule not initialized. Run: git submodule update --init")
    return path


@pytest.fixture(scope="session")
def spice_datasets_path() -> Path:
    """Path to the spice-datasets submodule."""
    path = FIXTURES_DIR / "spice-datasets"
    if not path.exists():
        pytest.skip("spice-datasets submodule not initialized. Run: git submodule update --init")
    return path


@pytest.fixture(scope="session")
def ltspice_subcircuits(ltspice_lib_path: Path) -> list[Path]:
    """List of all subcircuit files (.sub, .lib) in ltspice-lib."""
    sub_dir = ltspice_lib_path / "sub"
    files = list(sub_dir.glob("*.sub")) + list(sub_dir.glob("*.lib"))
    return sorted(files)


@pytest.fixture(scope="session")
def ltspice_demos(spice_datasets_path: Path) -> list[Path]:
    """List of all demo netlists in spice-datasets."""
    demos_dir = spice_datasets_path / "ltspice_demos"
    return sorted(demos_dir.glob("*.net"))


@pytest.fixture(scope="session")
def ltspice_examples(spice_datasets_path: Path) -> list[Path]:
    """List of all example netlists in spice-datasets."""
    examples_dir = spice_datasets_path / "ltspice_examples"
    return sorted(examples_dir.glob("*.net"))


@pytest.fixture(scope="session")
def ngspice_available() -> bool:
    """Check if ngspice is available in PATH."""
    return shutil.which("ngspice") is not None


@pytest.fixture(scope="session")
def openvaf_available() -> bool:
    """Check if OpenVAF (openvaf-r) is available in PATH."""
    return shutil.which("openvaf-r") is not None


@pytest.fixture
def require_ngspice(ngspice_available: bool):
    """Skip test if ngspice is not available."""
    if not ngspice_available:
        pytest.skip("ngspice not found in PATH")


@pytest.fixture
def require_openvaf(openvaf_available: bool):
    """Skip test if OpenVAF is not available."""
    if not openvaf_available:
        pytest.skip("openvaf-r not found in PATH")


@pytest.fixture(scope="session")
def ngspice_version(ngspice_available: bool) -> str | None:
    """Get ngspice version string."""
    if not ngspice_available:
        return None
    try:
        result = subprocess.run(
            ["ngspice", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        # First line typically contains version
        return result.stdout.split("\n")[0] if result.returncode == 0 else None
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
