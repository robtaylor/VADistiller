# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

VADistiller (Verilog-A Distiller) converts SPICE3 device models from C to Verilog-A. It is designed primarily for converting Ngspice device models. The generated models can be used in Ngspice itself or in VACASK.

## Commands

### Running Conversion

```bash
# Convert all configured device models
python3 xlat.py

# Convert specific device model(s)
python3 xlat.py resistor bjt

# Force reload of source files (ignore cached .pck files)
python3 xlat.py -f

# Convert only (skip validation)
python3 xlat.py -c

# Validate only (skip conversion)
python3 xlat.py -v

# Build specific variant (default, sn, or full)
python3 xlat.py -o sn

# Stop after a specific preprocessing step
python3 xlat.py -s load  # Options: pre, defs, structs, params, mapping, setup, temp, load, noise, post, valprep
```

### Running Tests

```bash
# Install test dependencies
uv sync --extra test

# Run all tests
uv run pytest

# Run specific test file
uv run pytest tests/test_netlist_parsing.py

# Run with verbose output
uv run pytest -v

# Skip slow simulation tests
uv run pytest -m "not slow"

# Run only tests that don't require simulators
uv run pytest -m "not requires_ngspice and not requires_openvaf"
```

### Dependencies

The project uses pycparser for parsing C code. GCC preprocessor (cpp) must be in system PATH.

Test dependencies (optional):
- **pytest** - Testing framework
- **PySpice** - SPICE netlist parsing

## Architecture

### Entry Point

- `xlat.py` - Main conversion driver that iterates through devices and orchestrates conversion + validation

### Configuration Files

- `xlat_cfg.py` - Global configuration (paths, model variants, converter/validator settings)
- `xlat_<device>.py` - Device-specific configuration (e.g., `xlat_r.py` for resistor, `xlat_bjt.py` for BJT)
  - Each defines a `config()` function returning device-specific settings
  - Optional `customize()` and `customize_post()` functions for AST manipulation
  - Optional `validation` dict for validation setup

### Core Package: `vadistiller/`

The `VADistiller` class uses a mixin architecture, composing functionality from multiple modules:

| Mixin | Purpose |
|-------|---------|
| `m_loading` | File loading and common processing |
| `m_structs` | `<dev>defs.h` processing |
| `m_params` | Parameter processing (`<dev>param.c`, `<dev>mparam.c`, `<dev>ask.c`, `<dev>mask.c`) |
| `m_vans` | Verilog-A namespace mapping |
| `m_setup` | `<dev>setup.c` processing |
| `m_temp` | `<dev>temp.c` processing |
| `m_load` | `<dev>load.c` processing (DC and transient) |
| `m_noise` | `<dev>noise.c` processing |
| `m_xlat` | Variable translation |
| `m_msgs` | Message printer translation |
| `m_opt_par` | Parameter optimization |
| `m_output` | Verilog-A code output |
| `m_toplevel` | Toplevel file loading and conversion |
| `m_goto` | Goto statement handling |

**Helper modules:**
- `astlib.py` - pycparser AST manipulation tools
- `transform.py` - C code transformations
- `c2va.py` - Output processed C AST as Verilog-A
- `evaluate.py` - Constant and expression evaluation
- `valimit.py` - Verilog-A helper functions for limiting

### Validation: `vadistiller/validate/`

- `validator.py` - Validates converted models by comparing SPICE simulation results
- `rawfile.py` - SPICE raw file parsing
- `dtwsub.py` - Dynamic time warping for waveform comparison

### Output

Converted Verilog-A models are output to the `models/` directory with variants:
- `models/` - Default variant
- `models/sn/` - Simplified noise variant (faster, valid only for small-signal noise analysis)
- `models/full/` - Full variant with all output variables

### Caching

Parsed C source files are cached as `.pck` (pickle) files (e.g., `xlat_r_default.pck`) to speed up subsequent runs. Delete these or use `-f` flag to force reloading.

## Key Configuration Concepts

Device configuration files (`xlat_<device>.py`) specify:
- `input_files` - Map of AST tags to source files (defs, dev, param, load, noise, etc.)
- `tree_patches` - Code patches applied to the loaded C AST
- `structures` - Model and instance structure definitions
- `terminals` - Verilog-A terminal names
- `internals_xlat` / `flows_xlat` - Node name translations
- `code_segments` - Order of code output sections
- `va_code` - Custom Verilog-A code fragments

## External Dependencies

- **Ngspice sources** - Required at path specified in `xlat_cfg.py` `config["sources"]`
- **pycparser fake libc** - Required at path specified in `config["fake_libc"]`
- **OpenVAF-reloaded** - For compiling generated Verilog-A during validation
- **VACASK** - Optional, for printing device model summary after conversion

## Test Fixtures

The test suite uses git submodules for LTSpice example data:

```bash
# Initialize submodules after cloning
git submodule update --init

# Submodules are located at:
# tests/fixtures/ltspice-lib - Component libraries and subcircuits
# tests/fixtures/spice-datasets - LTSpice demo and example netlists
```
