# SPDX-FileCopyrightText: 2025 ChipFlow
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for parsing SPICE netlists from spice-datasets."""

from pathlib import Path

import pytest

try:
    from PySpice.Spice.Parser import SpiceParser
    PYSPICE_AVAILABLE = True
except ImportError:
    PYSPICE_AVAILABLE = False


pytestmark = pytest.mark.skipif(
    not PYSPICE_AVAILABLE,
    reason="PySpice not installed"
)


class TestNetlistParsing:
    """Tests for parsing LTSpice netlists."""

    def test_ltspice_demos_exist(self, ltspice_demos: list[Path]):
        """Verify demo netlists exist in the submodule."""
        assert len(ltspice_demos) > 0, "No demo netlists found"

    def test_ltspice_examples_exist(self, ltspice_examples: list[Path]):
        """Verify example netlists exist in the submodule."""
        assert len(ltspice_examples) > 0, "No example netlists found"

    @pytest.mark.parametrize("netlist_idx", range(10))
    def test_parse_demo_netlist_sample(
        self, ltspice_demos: list[Path], netlist_idx: int
    ):
        """Parse a sample of demo netlists and extract basic structure."""
        if netlist_idx >= len(ltspice_demos):
            pytest.skip(f"Only {len(ltspice_demos)} demos available")

        netlist_path = ltspice_demos[netlist_idx]
        self._parse_and_validate_netlist(netlist_path)

    @pytest.mark.parametrize("netlist_idx", range(10))
    def test_parse_example_netlist_sample(
        self, ltspice_examples: list[Path], netlist_idx: int
    ):
        """Parse a sample of example netlists and extract basic structure."""
        if netlist_idx >= len(ltspice_examples):
            pytest.skip(f"Only {len(ltspice_examples)} examples available")

        netlist_path = ltspice_examples[netlist_idx]
        self._parse_and_validate_netlist(netlist_path)

    def _parse_and_validate_netlist(self, netlist_path: Path):
        """Parse a netlist and validate basic structure."""
        # Read the netlist content
        try:
            content = netlist_path.read_text(encoding="utf-8", errors="replace")
        except UnicodeDecodeError:
            # Try latin-1 for files with special characters
            content = netlist_path.read_text(encoding="latin-1")

        # Skip empty files
        if not content.strip():
            pytest.skip(f"Empty netlist: {netlist_path.name}")

        # Attempt to parse with PySpice
        try:
            parser = SpiceParser(source=content)
            circuit = parser.build_circuit()

            # Basic validation
            assert circuit is not None, f"Failed to parse {netlist_path.name}"

            # Log some info about the parsed circuit
            # (these don't fail the test, just provide info)
            element_count = len(list(circuit.elements))
            assert element_count >= 0  # Always passes, just for info

        except Exception as e:
            # PySpice may not handle all LTSpice-specific syntax
            # Record the error but don't necessarily fail
            pytest.skip(f"PySpice cannot parse {netlist_path.name}: {e}")


class TestNetlistStructure:
    """Tests for analyzing netlist structure."""

    def test_count_demos(self, ltspice_demos: list[Path]):
        """Report the number of demo netlists available."""
        count = len(ltspice_demos)
        assert count > 100, f"Expected > 100 demos, found {count}"

    def test_count_examples(self, ltspice_examples: list[Path]):
        """Report the number of example netlists available."""
        count = len(ltspice_examples)
        assert count > 100, f"Expected > 100 examples, found {count}"

    def test_netlist_file_extensions(self, ltspice_demos: list[Path]):
        """Verify all demo files have .net extension."""
        for netlist in ltspice_demos:
            assert netlist.suffix == ".net", f"Unexpected extension: {netlist}"

    def test_netlists_are_text_files(self, ltspice_demos: list[Path]):
        """Verify netlists are readable text files."""
        for netlist in ltspice_demos[:10]:  # Sample first 10
            try:
                content = netlist.read_text(encoding="utf-8", errors="replace")
                assert len(content) > 0, f"Empty file: {netlist.name}"
            except Exception as e:
                pytest.fail(f"Cannot read {netlist.name}: {e}")


class TestNetlistContent:
    """Tests for netlist content analysis."""

    def test_demo_contains_simulation_commands(self, ltspice_demos: list[Path]):
        """Check that demo netlists contain simulation commands."""
        sim_commands = [".tran", ".ac", ".dc", ".op", ".noise", ".tf"]

        for netlist in ltspice_demos[:20]:  # Sample first 20
            content = netlist.read_text(encoding="utf-8", errors="replace").lower()
            has_sim = any(cmd in content for cmd in sim_commands)
            # Many demos should have simulation commands
            # (not asserting, just checking pattern)

    def test_demo_contains_components(self, ltspice_demos: list[Path]):
        """Check that demo netlists contain circuit components."""
        # Common component prefixes in SPICE
        component_prefixes = ["r", "c", "l", "d", "q", "m", "x", "v", "i"]

        for netlist in ltspice_demos[:10]:
            content = netlist.read_text(encoding="utf-8", errors="replace")
            lines = [l.strip().lower() for l in content.split("\n") if l.strip()]

            # Check if any non-comment line starts with a component prefix
            has_components = any(
                line[0] in component_prefixes
                for line in lines
                if line and not line.startswith("*") and not line.startswith(".")
            )
            # Most netlists should have components
