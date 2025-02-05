# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Capacitor configuration and conversion

import re
from pycparser import c_ast

from vadistiller import astlib, transform, compiler

config = {
	"input_files": {
        # tag: file
        "defs":   "cap/capdefs.h", 
        "dev":    "cap/cap.c",  
        "param":  "cap/capparam.c",  
        "mparam": "cap/capmpar.c",  
        "ask":    "cap/capask.c", 
        "mask":   "cap/capmask.c", 
        "setup":  "cap/capsetup.c",  
        "temp":   "cap/captemp.c",  
        "load":   "cap/capload.c", 
    }, 
	"tree_patches": {
		"param": [
			(
				"if (!here->CAPmGiven) here->CAPm = 1.0;", 
				";"
			)
		], 
		"temp": [
			(
				"here->CAPdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
				"here->CAPdtempGiven;"
			)
		]
	}, 
    "comments": """
Model parameters tc1, tc2, w, l, bv_max, and cap were renamed to 
model_tc1, model_tc2, model_w, model_l, model_bv_max, and model_cap 
due to name conflicts with instance parameters. 

Parameter ic was removed. Initial conditions should be set via the 
simulator's initial conditions mechanism. 

Opvars i and p cause an internal node to be added to the model. If you 
need them comment out the appropriate section of config and rebuild 
the model. 
""", 
    "va_file": "capacitor.va", 
    "va_module": "sp_capacitor", 
    # Verilog-A terminal names
    "terminals": [ 
        "pos", 
        "neg", 
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": {}, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": {}, 
    # Grafted internal nodes, a set with entries of the form
    # (Verilog-A node name, node field name)
    "graft_internals": {},
    # Grafted matrix entries, dictionary of the form
    # matrix_entry_field : (node1_field, node2_field)
    "graft_matrix_entries": {}, 
    # Verilog-A names of terminals that should be grounded if not connected
    "ground_unconnected_terminals": [], 
	# Data structures
	"structures": {
        # cname: name, VA disambiguation prefix, tag, struct name
        "mod": [ "model", "m", "defs", "CAPmodel" ], 
        "inst": [ "instance", "i", "defs", "CAPinstance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {}, 
    # Model and instance parameters table
    "model_params_table": "CAPmPTable", 
    "instance_params_table": "CAPpTable", 
	# Ignore C namespace entries
    "ignore" : {
		"state": [
			re.compile("^CAPsensxp$"), 
		], 
		"mpar": [
			re.compile("^c$"), 
		], 
		"ipar": [
			re.compile("^sens_.+"), 
			re.compile("^m$"), re.compile("^off$"), 
			re.compile("^ic$"), # No initial condition
			# Comment out if you want opvars for capacitor current and power
			# Adds an extra internal node to the capacitor
			re.compile("^i$"), re.compile("^p$")
		], 
	}, 
    # Parameter renaming
    "instance_params_rename": {}, 
    "model_params_rename": {
        "tc1": "model_tc1", 
        "tc2": "model_tc2", 
        "w": "model_w", 
        "l": "model_l", 
        "bv_max": "model_bv_max", 
        "cap": "model_cap", 
    }, 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance parameters (replaces a parameter that exists)
    "graft_model_params": {},
    "graft_instance_params": {}, 
    # Function names
    "instance_param_write_func": "CAPparam",
    "model_param_write_func": "CAPmParam", 
    "instance_param_read_func": "CAPask", 
    "model_param_read_func": "CAPmAsk", 
    "setup_func": "CAPsetup",
    "temp_func": "CAPtemp",
    "load_func": "CAPload",
    "noise_func": None,
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [], 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        "PLACEHOLDER_INPUT_BEFORE": "", 
        "PLACEHOLDER_INPUT_AFTER": "" 
    }, 
    # Do not tag reactive part of the model
    "tag_react_model": False, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "CAPsetup" ), 
        ( "temp", "CAPtemp" ), 
        ( "load", "CAPload" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {}, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {}, 
}

validation = {
    "files": {
        "test.cir": """
            * Transient and AC validation
            v1 1 0 dc=0 ac=1 pulse 0 1 1m 1u 1u 1m 2m
            r1 1 2 r=1k
            c1 2 0 c=1u m=3
            .control
                set filetype=binary
                tran 0.01m 10m
                write tran.raw
                ac dec 10 1 1g
                write ac.raw
            .endc
            .end
        """, 
        "testva.cir": """
           * Transient and AC validation - Verilog-A
           .model cap sp_capacitor
            v1 1 0 dc=0 ac=1 pulse 0 1 1m 1u 1u 1m 2m
            r1 1 2 r=1k
            n1 2 0 cap c=1u _mfactor=3
            .control
                pre_osdi capacitor.osdi
                set filetype=binary
                tran 0.01m 10m
                write tranva.raw
                ac dec 10 1 1g
                write acva.raw
            .endc
            .end
        """, 
    }, 
    "run": [
        ["$(NGSPICE)", "-b", "test.cir"], 
        ["$(NGSPICE)", "-b", "testva.cir"], 
    ], 
    "reltol": 1e-3, 
    "check": [
        {	
            # file, plot index
            "file1": ("tran.raw", 0), 
            "file2": ("tranva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
                ("v(2)", "v(2)", 1e-6), 
                ("i(v1)", "i(v1)", 1e-12), 
            ]
        }, 
        {	
            # file, plot index
            "file1": ("ac.raw", 0), 
            "file2": ("acva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
                ("v(2)", "v(2)", 1e-6), 
                ("i(v1)", "i(v1)", 1e-12), 
            ]
        }, 
        
    ]
}

def prepare(dstl, config):
    # Struct definitions
    dstl.load("cap/capdefs.h", "defs")
    
    # Parameter definitions
    dstl.load("cap/cap.c", "dev")

    # Instance parameter set
    dstl.load("cap/capparam.c", "param", tree_patches=[
        (
            "if (!here->CAPmGiven) here->CAPm = 1.0;", 
            ";"
        )
    ])

    # Model parameter set
    dstl.load("cap/capmpar.c", "mparam")

    # Instance parameter get
    dstl.load("cap/capask.c", "ask")

    # Model parameter get
    dstl.load("cap/capmask.c", "mask")

    # Setup 
    dstl.load("cap/capsetup.c", "setup")

    # Temp
    dstl.load("cap/captemp.c", "temp", tree_patches=[
        (
            "here->CAPdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
            "here->CAPdtempGiven;"
        )
    ])

    # Load
    dstl.load("cap/capload.c", "load")

def convert(dstl, config):
    # Process definitions
    dstl.process_defs()

    # Load structures
    dstl.load_structs()

    # Fold ifs in instance parameter get, assume
    # - ckt->cktRhsOld is not nullptr
    # - ckt->CKTcurrentAnalysis is DOING_TRAN
    # This will keep the correct code for reading opvars. 
    func = astlib.func_def(dstl.data["ast"]["ask"], config["instance_param_read_func"])
    transform.fold_ifs(func, {
            ("ckt", "CKTrhsOld"): 1,
            ("ckt", "CKTcurrentAnalysis"): dstl.code2pflag["DOING_TRAN"],
        }, None
    )

    # Process parameters
    dstl.process_parameters()

    # Map nams to Verilog-A
    dstl.map_names_to_verilog_a()

    # Setup function
    dstl.process_setup()

    # Temp function
    dstl.process_temp()

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    
    # This will incorrectly detect the model input code block
    # But since we are not doing any limiting, it does not matter. 
    # Eliminate declaration of cond1 and all assignments to it
    transform.eliminate_declarations(lfunc, "cond1")
    transform.eliminate_assignments(lfunc, "cond1")
    # Fold ifs as if cond1 is 0
    transform.fold_ifs(lfunc, {
            "cond1": 0, 
        }, None
    )

    # Eliminate declaration and assignments to m
    transform.eliminate_declarations(lfunc, "m")
    transform.eliminate_assignments(lfunc, "m")
    # Eliminate scaling with m (assume m is 1)
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))
    dstl.process_load()

