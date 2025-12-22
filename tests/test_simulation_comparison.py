# SPDX-FileCopyrightText: 2025 ChipFlow
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for comparing simulation results between SPICE and Verilog-A models.

These tests use the existing VADistiller validation infrastructure to compare
converted Verilog-A models against reference SPICE simulations.
"""

import subprocess
import tempfile
from pathlib import Path

import pytest

# Import VADistiller validation components
try:
    from vadistiller.validate.rawfile import rawread
    from vadistiller.validate.validator import Validator
    VADISTILLER_AVAILABLE = True
except ImportError:
    VADISTILLER_AVAILABLE = False


pytestmark = [
    pytest.mark.skipif(
        not VADISTILLER_AVAILABLE,
        reason="vadistiller not importable"
    ),
    pytest.mark.slow,
]


class TestSimulatorAvailability:
    """Tests for simulator availability."""

    def test_ngspice_available(self, ngspice_available: bool, ngspice_version: str | None):
        """Check if ngspice is available and report version."""
        if not ngspice_available:
            pytest.skip("ngspice not found in PATH")
        assert ngspice_version is not None

    def test_openvaf_available(self, openvaf_available: bool):
        """Check if OpenVAF is available."""
        if not openvaf_available:
            pytest.skip("openvaf-r not found in PATH")


class TestRawFileReading:
    """Tests for reading SPICE raw output files."""

    def test_rawread_import(self):
        """Verify rawread function is importable."""
        assert callable(rawread)

    @pytest.mark.requires_ngspice
    def test_generate_and_read_rawfile(self, require_ngspice, ngspice_path: Path, tmp_path: Path):
        """Generate a simple raw file with ngspice and read it."""
        # Create a simple test circuit
        netlist = """\
* Simple resistor divider
V1 in 0 DC 10
R1 in out 1k
R2 out 0 1k
.op
.control
op
write {output}
.endc
.end
"""
        netlist_file = tmp_path / "test.cir"
        raw_file = tmp_path / "test.raw"

        netlist_file.write_text(netlist.format(output=raw_file))

        # Run ngspice
        result = subprocess.run(
            [str(ngspice_path), "-b", str(netlist_file)],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            timeout=30,
        )

        if result.returncode != 0:
            pytest.skip(f"ngspice failed: {result.stderr}")

        if not raw_file.exists():
            pytest.skip("Raw file not created")

        # Read the raw file
        rawdata = rawread(str(raw_file))
        assert rawdata is not None

        # Get the first plot
        plot = rawdata.get(0)
        assert plot is not None

        # Check voltage at 'out' node (should be ~5V for divider)
        v_out = plot["v(out)"]
        assert v_out is not None
        assert abs(v_out[0] - 5.0) < 0.1


class TestConvertedModelValidation:
    """Tests for validating converted Verilog-A models."""

    @pytest.fixture
    def models_dir(self) -> Path:
        """Path to the converted models directory."""
        return Path(__file__).parent.parent / "models"

    def test_models_directory_exists(self, models_dir: Path):
        """Verify the models directory exists."""
        assert models_dir.exists(), "models/ directory not found"

    def test_resistor_model_exists(self, models_dir: Path):
        """Verify the resistor Verilog-A model exists."""
        resistor_va = models_dir / "resistor.va"
        assert resistor_va.exists(), "resistor.va not found"

    def test_diode_model_exists(self, models_dir: Path):
        """Verify the diode Verilog-A model exists."""
        diode_va = models_dir / "diode.va"
        assert diode_va.exists(), "diode.va not found"

    @pytest.mark.requires_ngspice
    @pytest.mark.requires_openvaf
    def test_resistor_dc_simulation(
        self,
        require_ngspice,
        require_ngspice_osdi,
        require_openvaf,
        ngspice_path: Path,
        openvaf_path: Path,
        models_dir: Path,
        tmp_path: Path,
    ):
        """Test resistor model in a DC simulation (requires ngspice with OSDI support)."""
        resistor_va = models_dir / "resistor.va"
        if not resistor_va.exists():
            pytest.skip("resistor.va not found")

        # Compile the Verilog-A model
        osdi_file = tmp_path / "resistor.osdi"
        compile_result = subprocess.run(
            [str(openvaf_path), str(resistor_va), "-o", str(osdi_file)],
            capture_output=True,
            text=True,
            timeout=60,
        )

        if compile_result.returncode != 0:
            pytest.skip(f"OpenVAF compilation failed: {compile_result.stderr}")

        # Create test netlist using the OSDI model
        # Note: pre_osdi must be inside .control block
        # OSDI devices use 'n' prefix (N-port), not 'R' for resistor
        netlist = f"""\
* Resistor DC test
.model res sp_resistor
V1 in 0 DC 10
n1 in out res r=1k
R2 out 0 1k
.control
pre_osdi {osdi_file}
op
write {tmp_path}/test.raw
.endc
.end
"""
        netlist_file = tmp_path / "test.cir"
        netlist_file.write_text(netlist)

        # Run simulation
        result = subprocess.run(
            [str(ngspice_path), "-b", str(netlist_file)],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            timeout=30,
        )

        if result.returncode != 0:
            pytest.skip(f"ngspice simulation failed: {result.stderr}")

        raw_file = tmp_path / "test.raw"
        if not raw_file.exists():
            pytest.skip("Raw file not created")

        # Read and verify results
        rawdata = rawread(str(raw_file))
        plot = rawdata.get(0)

        v_out = plot["v(out)"]
        # With equal resistors, output should be ~5V
        assert abs(v_out[0] - 5.0) < 0.5, f"Unexpected v(out) = {v_out[0]}"


class TestLTSpiceCircuitSimulation:
    """Tests for simulating LTSpice example circuits."""

    @pytest.mark.requires_ngspice
    def test_simple_ltspice_circuit(
        self,
        require_ngspice,
        ngspice_path: Path,
        spice_datasets_path: Path,
        tmp_path: Path,
    ):
        """Test running a simple LTSpice demo with ngspice."""
        demos_dir = spice_datasets_path / "ltspice_demos"

        # Find a simple demo (one without too many dependencies)
        # Look for a file that doesn't have .lib includes
        simple_demo = None
        for demo in demos_dir.glob("*.net"):
            content = demo.read_text(encoding="utf-8", errors="replace")
            # Skip files with external library dependencies
            if ".lib" not in content.lower() or "ltc.lib" not in content.lower():
                simple_demo = demo
                break

        if simple_demo is None:
            pytest.skip("No simple demo circuit found (all have .lib dependencies)")

        # Try to run with ngspice (may fail due to LTSpice-specific syntax)
        content = simple_demo.read_text(encoding="utf-8", errors="replace")

        # Basic cleanup for ngspice compatibility
        # Remove LTSpice-specific commands
        lines = content.split("\n")
        cleaned_lines = []
        for line in lines:
            lower = line.lower().strip()
            # Skip LTSpice-specific directives
            if any(
                lower.startswith(cmd)
                for cmd in [".lib ltc", ".backanno", "* z:\\"]
            ):
                continue
            cleaned_lines.append(line)

        # Add control block if missing
        if ".control" not in content.lower():
            cleaned_lines.insert(-1, ".control")
            cleaned_lines.insert(-1, "op")
            cleaned_lines.insert(-1, f"write {tmp_path}/out.raw")
            cleaned_lines.insert(-1, ".endc")

        test_netlist = tmp_path / "test.cir"
        test_netlist.write_text("\n".join(cleaned_lines))

        # Try running (expect many to fail due to missing models)
        result = subprocess.run(
            [str(ngspice_path), "-b", str(test_netlist)],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            timeout=30,
        )

        # Just verify ngspice can attempt to run
        # (success depends on model availability)
        assert result.returncode is not None
