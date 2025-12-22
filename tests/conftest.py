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

# Known location for OpenVAF binary
OPENVAF_PATH = Path.home() / "Code/ChipFlow/reference/OpenVAF/target/release/openvaf-r"

# Known location for ngspice (homebrew on macOS)
NGSPICE_HOMEBREW_PATH = Path("/opt/homebrew/bin/ngspice")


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
def ngspice_path() -> Path | None:
    """Get path to ngspice binary, checking known locations and PATH."""
    # Check homebrew location first (macOS)
    if NGSPICE_HOMEBREW_PATH.exists():
        return NGSPICE_HOMEBREW_PATH
    # Fall back to PATH
    path_binary = shutil.which("ngspice")
    if path_binary:
        return Path(path_binary)
    return None


@pytest.fixture(scope="session")
def ngspice_available(ngspice_path: Path | None) -> bool:
    """Check if ngspice is available."""
    return ngspice_path is not None


@pytest.fixture(scope="session")
def openvaf_path() -> Path | None:
    """Get path to OpenVAF binary, checking known locations and PATH."""
    # Check known location first
    if OPENVAF_PATH.exists():
        return OPENVAF_PATH
    # Fall back to PATH
    path_binary = shutil.which("openvaf-r")
    if path_binary:
        return Path(path_binary)
    return None


@pytest.fixture(scope="session")
def openvaf_available(openvaf_path: Path | None) -> bool:
    """Check if OpenVAF (openvaf-r) is available."""
    return openvaf_path is not None


@pytest.fixture
def require_ngspice(ngspice_available: bool):
    """Skip test if ngspice is not available."""
    if not ngspice_available:
        pytest.skip("ngspice not found in PATH")


@pytest.fixture
def require_openvaf(openvaf_available: bool, openvaf_path: Path | None):
    """Skip test if OpenVAF is not available."""
    if not openvaf_available:
        pytest.skip("openvaf-r not found")


@pytest.fixture(scope="session")
def ngspice_version(ngspice_path: Path | None) -> str | None:
    """Get ngspice version string."""
    if not ngspice_path:
        return None
    try:
        result = subprocess.run(
            [str(ngspice_path), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        # First line typically contains version
        return result.stdout.split("\n")[0] if result.returncode == 0 else None
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None


@pytest.fixture(scope="session")
def ngspice_osdi_available(ngspice_path: Path | None) -> bool:
    """Check if ngspice has OSDI support compiled in."""
    if not ngspice_path:
        return False
    try:
        # Try to load a non-existent OSDI file - if OSDI is supported,
        # ngspice will complain about the file, not the command
        result = subprocess.run(
            [str(ngspice_path), "-b", "-c", "pre_osdi /nonexistent.osdi"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        # If OSDI is supported, error will mention file not found
        # If not supported, error will be about unknown command
        return "osdi" in result.stderr.lower() or "no such file" in result.stderr.lower()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


@pytest.fixture
def require_ngspice_osdi(ngspice_osdi_available: bool):
    """Skip test if ngspice doesn't have OSDI support."""
    if not ngspice_osdi_available:
        pytest.skip("ngspice does not have OSDI support compiled in")
