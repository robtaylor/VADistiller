# Common configuration

# Set to True if you want to pickle the distiller object 
# with parsed files and reuse it on all subsequent calls. 
# This speeds up the development of converters called in 
# mod.convert(). If any changes are made to converters 
# called in mod.prepare() or the configuration is changed 
# delete the pickle file to force parsing of input files. 
# Setting this to False always parses the input files and 
# skips pickling of the distiller object. 
develop = False

# Set to True if you want to skip validation. 
skip_validation = False

# Converter configuration
config = {
    "style": "ngspice", 
    "sources": "/home/arpadb/ngspice/ngspice-pre-44", 
    "devices_directory": "src/spicelib/devices", 
    "output_directories": [ "models", "/home/arpadb/sim/VACASK/devices/spice" ], 
    # "version": "2.0" # autodetect with "git describe --tags"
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
    }, 
    # SPICE cp_ variable name to $simparam name translation
    "cp_var_translate": {
        "scale": "scale", 
        "DIOgradingCoeffMax": "DIOgradingCoeffMax", 
        "ng_nomodcheck": "nomodcheck", 
        "gclimit": "gclimit"
    }, 
    # Translation of ckt structure members into $simparam expressions. 
    "ckt_member_translate": {
        # Should be $simparam("gmin")+$simparam("gdev")
        # VACASK sets $simparam("gmin") to gmin+gdev and
        #             $simparam("gdev") to gdev
        # so $simparam("gmin") will be fine
        "CKTgmin":    '$simparam("gmin", 1e-12)',       # Default value is provided for the case parameter is not available
        "CKTnomTemp": '($simparam("tnom", 27)+273.15)', # CKTnomTemp is in K, Verlog-A tnom is in oC
                                                        # Default value is provided for the case Verilog-A tnom is not available
        "CKTtemp":    '$temperature', 					# CKTtemp is in K, Verilog-A $temperature is in K, always available
        "CKTepsmin":  '$simparam("epsmin", 1e-28)', 	# Default value is provided for the case parameter is not available
        "CKTreltol":  '$simparam("reltol", 1e-9)', 		# Default value is provided for the case parameter is not available
        "CKTvoltTol": '$simparam("vntol", 1e-6)', 
        "CKTabstol":  '$simparam("abstol", 1e-12)', 
    }, 
}

# Validation configuration
validation = {
    # Path to OpenVAF
    "compiler": "/home/arpadb/sim/build.VACASK/Release/simulator/openvaf-r", 
    # Overwrite existing workdir (makes sense when workdir is not None)
    "cleanup": True, 
    # Path to VACASK for dumping model information
    "vacask": "/home/arpadb/sim/build.VACASK/Release/simulator/vacask", 
    # Path to Ngspice simulator (will replace $(NGSPICE) in validation command lines)
    "ngspice": "/usr/local/bin/ngspice", 
}
