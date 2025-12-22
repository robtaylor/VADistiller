# SPDX-FileCopyrightText: 2025 ChipFlow
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for extracting subcircuits and models from ltspice-lib."""

import re
from dataclasses import dataclass
from pathlib import Path

import pytest


@dataclass
class SubcircuitInfo:
    """Information about a parsed subcircuit."""

    name: str
    nodes: list[str]
    components: list[str]
    models: list[str]
    source_file: Path


def parse_subcircuit_file(filepath: Path) -> list[SubcircuitInfo]:
    """Parse a .sub or .lib file and extract subcircuit definitions.

    Args:
        filepath: Path to the subcircuit file

    Returns:
        List of SubcircuitInfo objects for each subcircuit found
    """
    try:
        content = filepath.read_text(encoding="utf-8", errors="replace")
    except UnicodeDecodeError:
        content = filepath.read_text(encoding="latin-1")

    subcircuits = []
    current_subckt = None
    current_nodes = []
    current_components = []
    current_models = []

    # Regex for subcircuit definition
    subckt_pattern = re.compile(r"\.subckt\s+(\S+)\s*(.*)", re.IGNORECASE)
    ends_pattern = re.compile(r"\.ends\b", re.IGNORECASE)
    model_pattern = re.compile(r"\.model\s+(\S+)\s+(\S+)", re.IGNORECASE)

    for line in content.split("\n"):
        line = line.strip()

        # Skip empty lines and comments
        if not line or line.startswith("*"):
            continue

        # Check for subcircuit start
        match = subckt_pattern.match(line)
        if match:
            current_subckt = match.group(1)
            nodes_str = match.group(2).strip()
            # Split nodes, handling optional parameters
            current_nodes = nodes_str.split() if nodes_str else []
            current_components = []
            current_models = []
            continue

        # Check for subcircuit end
        if ends_pattern.match(line):
            if current_subckt:
                subcircuits.append(
                    SubcircuitInfo(
                        name=current_subckt,
                        nodes=current_nodes,
                        components=current_components,
                        models=current_models,
                        source_file=filepath,
                    )
                )
            current_subckt = None
            continue

        # Check for model definition
        match = model_pattern.match(line)
        if match:
            current_models.append(match.group(1))
            continue

        # If inside subcircuit, collect component lines
        if current_subckt and not line.startswith("."):
            # First token is component name
            parts = line.split()
            if parts:
                current_components.append(parts[0])

    return subcircuits


class TestSubcircuitExtraction:
    """Tests for subcircuit extraction from ltspice-lib."""

    def test_subcircuits_exist(self, ltspice_subcircuits: list[Path]):
        """Verify subcircuit files exist in the submodule."""
        assert len(ltspice_subcircuits) > 0, "No subcircuit files found"

    def test_subcircuit_file_count(self, ltspice_subcircuits: list[Path]):
        """Report the number of subcircuit files."""
        count = len(ltspice_subcircuits)
        # The submodule has 1500+ files
        assert count > 100, f"Expected > 100 subcircuit files, found {count}"

    def test_parse_4n25_optocoupler(self, ltspice_lib_path: Path):
        """Parse the 4N25 optocoupler subcircuit."""
        filepath = ltspice_lib_path / "sub" / "4N25.sub"
        if not filepath.exists():
            pytest.skip("4N25.sub not found")

        subcircuits = parse_subcircuit_file(filepath)
        assert len(subcircuits) == 1

        subckt = subcircuits[0]
        assert subckt.name == "4N25"
        assert len(subckt.nodes) == 5  # 5-pin device
        assert len(subckt.components) > 0
        assert "LD" in subckt.models or "NP" in subckt.models

    @pytest.mark.parametrize("file_idx", range(20))
    def test_parse_subcircuit_sample(
        self, ltspice_subcircuits: list[Path], file_idx: int
    ):
        """Parse a sample of subcircuit files."""
        if file_idx >= len(ltspice_subcircuits):
            pytest.skip(f"Only {len(ltspice_subcircuits)} files available")

        filepath = ltspice_subcircuits[file_idx]
        subcircuits = parse_subcircuit_file(filepath)

        # Most files should contain at least one subcircuit
        # Some .lib files might be model-only
        assert isinstance(subcircuits, list)

    def test_extract_subcircuit_nodes(self, ltspice_lib_path: Path):
        """Extract and validate subcircuit node definitions."""
        sub_dir = ltspice_lib_path / "sub"

        # Sample a few files and check node extraction
        sample_files = list(sub_dir.glob("*.sub"))[:10]

        for filepath in sample_files:
            subcircuits = parse_subcircuit_file(filepath)
            for subckt in subcircuits:
                # Nodes should be strings
                assert all(isinstance(n, str) for n in subckt.nodes)
                # Most subcircuits should have at least 2 nodes
                if subckt.nodes:
                    assert len(subckt.nodes) >= 2, f"{subckt.name} has < 2 nodes"


class TestModelExtraction:
    """Tests for extracting SPICE models from subcircuit files."""

    def test_extract_models_from_known_file(self, ltspice_lib_path: Path):
        """Extract model definitions from 4N25.sub which is known to have models."""
        filepath = ltspice_lib_path / "sub" / "4N25.sub"
        if not filepath.exists():
            pytest.skip("4N25.sub not found")

        subcircuits = parse_subcircuit_file(filepath)
        assert len(subcircuits) == 1

        subckt = subcircuits[0]
        # 4N25 should have LD (diode) and NP (NPN) models
        assert len(subckt.models) >= 2, f"Expected 2+ models, found: {subckt.models}"
        assert "LD" in subckt.models
        assert "NP" in subckt.models

    def test_model_types_in_known_files(self, ltspice_lib_path: Path):
        """Identify model types in subcircuit files known to contain models."""
        sub_dir = ltspice_lib_path / "sub"

        # Files known to contain embedded models
        known_files = ["4N25.sub", "4N27.sub", "CNY17.sub"]
        model_types = set()
        model_pattern = re.compile(r"\.model\s+\S+\s+(\S+)", re.IGNORECASE)

        for filename in known_files:
            filepath = sub_dir / filename
            if not filepath.exists():
                continue

            try:
                content = filepath.read_text(encoding="utf-8", errors="replace")
            except UnicodeDecodeError:
                content = filepath.read_text(encoding="latin-1")

            for match in model_pattern.finditer(content):
                model_type = match.group(1).upper()
                # Strip any parameters
                model_type = model_type.split("(")[0]
                model_types.add(model_type)

        # Should find common device types (D for diode, NPN for transistor)
        assert len(model_types) > 0, f"No model types found. Checked: {known_files}"


class TestSubcircuitCompatibility:
    """Tests for subcircuit compatibility with VADistiller."""

    def test_identify_compatible_devices_in_known_files(self, ltspice_lib_path: Path):
        """Identify subcircuits that use devices VADistiller can convert."""
        sub_dir = ltspice_lib_path / "sub"

        # VADistiller-supported device types (from README)
        supported_types = {
            "D",  # Diode
            "NPN", "PNP",  # BJT
            "NMOS", "PMOS",  # MOSFETs
            "NJF", "PJF",  # JFETs
        }

        # Test with known files that have embedded models
        known_files_with_models = ["4N25.sub", "4N27.sub", "CNY17.sub"]
        model_pattern = re.compile(r"\.model\s+\S+\s+(\S+)", re.IGNORECASE)

        compatible_files = []
        for filename in known_files_with_models:
            filepath = sub_dir / filename
            if not filepath.exists():
                continue

            try:
                content = filepath.read_text(encoding="utf-8", errors="replace")
            except UnicodeDecodeError:
                content = filepath.read_text(encoding="latin-1")

            file_types = set()
            for match in model_pattern.finditer(content):
                model_type = match.group(1).upper().split("(")[0]
                file_types.add(model_type)

            # Check if file uses supported types
            if file_types & supported_types:
                compatible_files.append(filename)

        # 4N25 and similar optocouplers use NPN transistors and diodes
        assert len(compatible_files) > 0, f"No compatible files found among {known_files_with_models}"

    def test_4n25_uses_supported_devices(self, ltspice_lib_path: Path):
        """Verify 4N25 optocoupler uses VADistiller-supported device types."""
        filepath = ltspice_lib_path / "sub" / "4N25.sub"
        if not filepath.exists():
            pytest.skip("4N25.sub not found")

        subcircuits = parse_subcircuit_file(filepath)
        assert len(subcircuits) == 1

        # 4N25 contains NPN transistor and diode models
        # These are types that VADistiller can convert
        subckt = subcircuits[0]
        assert "NP" in subckt.models  # NPN transistor model
        assert "LD" in subckt.models  # Diode model
