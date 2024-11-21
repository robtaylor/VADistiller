"""
This is Veriog-A Distiller. 
The following submodules are available:

Helpers:
  astlib    .. basic pycparser AST manipulation tools
  compile   .. wrappers for compiling and dumping code
  evaluate  .. evaluation of constants and expressions
  transform .. C code transformations

Distiller mixins: 
  m_basics  .. distiller setup
  m_loading .. file loading and common processing
  m_structs .. <dev>defs.h processing
  m_params  .. parameter processing <dev>.c
			   <dev>param.c, <dev>mparam.c, 
			   <dev>ask.c, <dev>mask.c
  m_vans    .. Verilog-A namespace mapping
  m_setup   .. <dev>setup.c processing
  m_xlat    .. variable translation
  m_output  .. Verilog-A code output

distiller .. main module with the VADistiller class
"""
