import re

from vadistiller.distiller import VADistiller
from vadistiller import astlib, transform

config = {
    "style": "ngspice", 
    "sources": "/home/arpadb/ngspice/ngspice-pre-44", 
    "devices_directory": "src/spicelib/devices", 
    "output_directory": ".", 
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
    "genmodel_struct": "GENmodel",         
    "geninstance_struct": "GENinstance", 
}

# Device-specific
config.update({
    "comments": """
Parameter m was replaced with builtin Verilog-A parameter $mfactor. 

All parameters and opvars refer to a single parallel instance, 
even if $mfactor>1. 

Parameter off was removed. Bypassing is not available in Verilog-A. 

Model parameters tc1, tc2, tce, w, l, bv_max, and r were renamed to 
model_tc1, model_tc2, model_tc3, model_w, model_l, model_bv_max, and model_r 
due to name conflicts with instance parameters. 
""", 
    "va_file": "resistor.va", 
	"va_module": "sp_resistor", 
    # Verilog-A terminal names
    "terminals": [ 
        "pos", 
        "neg", 
    ], 
    # Model and instance structure name
    "model_struct": "RESmodel", 
	"instance_struct": "RESinstance", 
    # Model and instance parameters table
    "model_params_table": "RESmPTable", 
	"instance_params_table": "RESpTable", 
	# Compiled regexps matching state fields of states that should be ignored
    "states_ignore": [], 
    # Parameter renaming
    "instance_params_rename": {}, 
    "model_params_rename": {
        "tc1": "model_tc1", 
        "tc2": "model_tc2", 
        "tce": "model_tce", 
        "w": "model_w", 
        "l": "model_l", 
        "bv_max": "model_bv_max", 
        "r": "model_r", 
    }, 
    # Ignore some parameters - compiled regexp list
    "instance_params_ignore": [ 
        re.compile("^sens_.+"), 
        re.compile("^ac$"), # Ignore ac resistance value (not supported by Verilog-A)
        re.compile("^m$"), re.compile("^off$"), 
    ], 
    "model_params_ignore": [], 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Structure fields to ignore (list of compiled regexps)
    # Ignore model type field (not removed automatically because it is of type int)
    "instance_fields_ignore": [], 
	"model_fields_ignore": [ re.compile("^model$") ], 
    # Graft model and instance structure fields (replaces a field that exists)
    "graft_model_fields": [], 
    "graft_instance_fields": [], 
    # Graft model and instance parameters (replaces a parameter that exists)
    "graft_model_params": [],
    "graft_instance_params": [], 
	# Function names
    "instance_param_write_func": "RESparam",
    "model_param_write_func": "RESmParam", 
    "instance_param_read_func": "RESask", 
    "model_param_read_func": "RESmodAsk", 
})

dstl = VADistiller(config, debug=1)

# Struct definitions
dstl.load("res/resdefs.h", "devdefs")
dstl.process_structs()

# Parameter definitions
dstl.load("res/res.c", "dev")

# Instance parameter set
dstl.load("res/resparam.c", "devparam", tree_patches=[
    # Tree patch to remove AlmostEqualUlps() call
    (
        "if ( AlmostEqualUlps( value->rValue, 0, 3 ) ) value->rValue = 0.001;", 
        ";"
    )
])

# Model parameter set
dstl.load("res/resmpar.c", "devmparam")

# Instance parameter get
dstl.load("res/resask.c", "devask")

# Model parameter get
dstl.load("res/resmask.c", "devmask")

# Fold ifs in instance parameter get, assume
# - ckt->cktRhsOld is not nullptr
# - ckt->CKTcurrentAnalysis is DOING_TRAN
# This will keep the correct code for reading opvars. 
func = astlib.func_def(dstl.data["ast"]["devask"], config["instance_param_read_func"])
transform.fold_ifs(func, {
        ("ckt", "CKTrhsOld"): 1,
        ("ckt", "CKTcurrentAnalysis"): dstl.code2pflag["DOING_TRAN"],
    }, None
)

# Process parameters
dstl.process_parameters()

# Map nams to Verilog-A
dstl.map_names_to_verilog_a()

# Output
print(dstl.va_output())
