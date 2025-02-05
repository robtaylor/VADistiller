# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""
This is Veriog-A Distiller. 
The following submodules are available:

Helpers:
  astlib     .. basic pycparser AST manipulation tools
  compile    .. wrappers for compiling and dumping code
  evaluate   .. evaluation of constants and expressions
  transform  .. C code transformations
  c2va       .. output processed C AST as Verilog-A
  valimit    .. helper Verilog-A functions for implementing limiting

Distiller mixins: 
  m_basics   .. distiller setup
  m_loading  .. file loading and common processing
  m_structs  .. <dev>defs.h processing
  m_params   .. parameter processing <dev>.c
                <dev>param.c, <dev>mparam.c, 
                <dev>ask.c, <dev>mask.c
  m_vans     .. Verilog-A namespace mapping
  m_setup    .. <dev>setup.c processing
  m_temp     .. <dev>temp.c processing
  m_load     .. <dev>load.c processing
  m_noise    .. <dev>noise.c processing
  m_xlat     .. variable translation
  m_msgs     .. message printer translation
  m_opt_par  .. optimize parameters
  m_output   .. Verilog-A code output
  m_toplevel .. toplevel file loading and conversion code

distiller .. main module with the VADistiller class

Validation:
  validate.rawfile .. raw file loading
"""
