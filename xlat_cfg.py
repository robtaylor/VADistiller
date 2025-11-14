# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Common configuration

# If no pickled distiller is found a new distiller object 
# is created. At creation the distiller object is pickled. 
# In subsequent runs if full conversion is not forced 
# the pickled distiller will be used thus avoiding costly 
# parsing of source files. 

# Converter debug level
converter_debug = 1

# Validator debug level
validator_debug = 2

# List of devices to process (i.e. suffixes for xlat_<suffix>.py)
# when xlat.py is invoked without arguments. 
what = [
    "r", 
    "c", 
    "l", 
    "dio", 
    "bjt", 
    "jfet1", 
    "jfet2",
    "mes1", 
    "mos1", 
    "mos2", 
    "mos3", 
    "mos6", 
    "mos9", 
    "vdmos", 
    "bsim3v3", 
    "bsim4v8", 
]

# Model variants to build
variants = {
    # Full noise, not all output variables
    # Medium speed, exact in all noise analyses
    "default": {
        "dir_suffix": "", 
        "config": {
            "simplified_noise": False, 
            "outvars_intnodes": False, 
        }
    }, 
    # Simplified noise, not all output variables
    # Fastest, not exact in advanced noise analyses
    "sn": {
        "dir_suffix": "sn", 
        "config": {
            "simplified_noise": True, 
            "outvars_intnodes": False, 
        }
    }, 
    # Full noise, all output variables
    # Slowest, exact in all noise analyses
    "full": {
        "dir_suffix": "full", 
        "config": {
            "simplified_noise": False, 
            "outvars_intnodes": True, 
        }
    }, 
}

# Converter configuration
config = {
    #
    # Toplevel conversion driver settings
    #
    # Add output variables that may create implicit equations in OpenVAF. 
    # Set to True if you want all output variables. 
    "outvars_intnodes": False, 
    # Use simplified noise model (valid only for small-signal noise analysis)
    # Full noise model (one that includes capacitive currents) may create 
    # implicit equations in OpenVAF. 
    # If you intend to use the model in any other noise analysis 
    # (e.g. transient noise) set this to False. 
    "simplified_noise": True, 
    
    #
    # General settings (used by the converter)
    #
    "style": "ngspice", 
    "sources": "/home/arpadb/ngspice/ngspice-pre-46", 
    "devices_directory": "src/spicelib/devices", 
    "output_directories": [ "models", "/home/arpadb/sim/VACASK/devices/spice" ], 
    # "version": "2.0" # autodetect with "git describe --tags"
    "version_origin": "https://sourceforge.net/u/arpadbuermen/ngspice/ci/vadng-pre-46/tree/", 
    "fake_libc": "/usr/share/python3-pycparser/fake_libc_include", 
    "header_path": [
        "src/include", 
        "src/include/ngspice", 
        "build/src/include" 
    ], 
    # Need to define blank macros for various GCC stuff
    "defines": { 
        # A macro that is defined, but has no value
        "LINUX": None, 
        "NOBYPASS": None, 
        # A macro with arguments
        "__attribute__(...)": "", 
        # A macro with a value
        "__THROW": "", 
        "__inline": "", 
        "__port": "", 
        "__nonnull(...)": "", 
        "__attribute_deprecated_msg__(...)": "", 
        # "__asm__": "", 
        "__volatile__(...)": "", 
        "__BEGIN_DECLS": "",
        "__END_DECLS": "", 
    }, 
    # Generic model and instance structure name
    "genmodel_struct": "GENmodel",         
    "geninstance_struct": "GENinstance", 
    # Intiial if folding
    "initial_if_folding": {
        ("ckt", "CKTcopyNodesets"): 0,
        # Ngspice compatibility
        ("newcompat", "ps"): 0,
        ("newcompat", "lt"): 0,
		("newcompat", "s3"): 0,
    }, 
    # SPICE cp_ variable name to $simparam name translation
    "cp_var_translate": {
        "scale":              ("cpscale", None), 
        "DIOgradingCoeffMax": ("DIOgradingCoeffMax", None), 
        "ng_nomodcheck":      ("nomodcheck", None), 
        "gclimit":            ("gclimit", None), 
    }, 
    # Translation of ckt structure members into $simparam expressions. 
    "ckt_member_translate": {
        # Should be $simparam("gmin")+$simparam("gdev")
        # VACASK sets $simparam("gmin") to gmin+gdev and
        #             $simparam("gdev") to gdev
        # so $simparam("gmin") will be fine
        "CKTgmin":    ("gmin", '$simparam("gmin", 1e-12)'),       
        "CKTnomTemp": ("tnom", '($simparam("tnom", 27)+273.15)'), # CKTnomTemp is in K, Verlog-A tnom is in oC
        "CKTtemp":    (None, '$temperature'),                     # CKTtemp is in K, Verilog-A $temperature is in K, always available
        "CKTepsmin":  ("epsmin", '$simparam("epsmin", 1e-28)'),   
        "CKTreltol":  ("reltol", '$simparam("reltol", 1e-3)', 'const'),    
        "CKTvoltTol": ("voltol", '$simparam("vntol", 1e-6)', 'const'), 
        "CKTabstol":  ("curtol", '$simparam("abstol", 1e-12)', 'const'), 
        "CKTtime":    (None, '$abstime'), 
		"CKTdefaultMosM":  ("defm", '$simparam("defm", 1)', 'const'), 
		"CKTdefaultMosL":  ("defl", '$simparam("defl", 1e-4)', 'const'), 
		"CKTdefaultMosW":  ("defw", '$simparam("defw", 1e-4)', 'const'), 
		"CKTdefaultMosAD": ("defad", '$simparam("defad", 0)', 'const'), 
		"CKTdefaultMosAS": ("defas", '$simparam("defas", 0)', 'const'), 
		"CKTfixLimit":  ("oldlimit", '$simparam("oldlimit", 0)', 'const'), 
        "CKTbadMos3":   ("badmos3", '$simparam("badmos3", 0)', 'const'), 
    }, 
    # Tag reactive part of the model by default
    "tag_react_model": True, 
	# Off parameter name
	"off_parameter": "off", 
	# Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Dump residuals
    "skip_residuals": False, 
    # Initalize everything you can to 0
    "initialize_variables": True, 
}

# Validation configuration
validation = {
    # Path to OpenVAF
    # "compiler": "/home/arpadb/sim/build.VACASK/Release/simulator/openvaf-r", 
    "compiler": "/usr/local/bin/openvaf-r", 
    # Compiler options
    "compiler_options": [ "-D__NGSPICE__" ], 
    # Remove workdir after validation
    "cleanup": False, 
    # Path to VACASK for dumping model information
    "vacask": "/home/arpadb/sim/build.VACASK/Release/simulator/vacask", 
    # Path to Ngspice simulator (will replace $(NGSPICE) in validation command lines)
    "ngspice": "/usr/local/bin/ngspice", 
    # Directory where validation subdirectories will be created
    "directory": "models", 
}
