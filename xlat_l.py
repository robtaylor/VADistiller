# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Inductor configuration and conversion

import re
from pycparser import c_ast

from vadistiller import astlib, transform, compiler

config = {
	"input_files": {
        # tag: file
        "defs":   "ind/inddefs.h", 
        "dev":    "ind/ind.c",  
        "param":  "ind/indparam.c",  
        "mparam": "ind/indmpar.c",  
        "ask":    "ind/indask.c", 
        "mask":   "ind/indmask.c", 
        "setup":  "ind/indsetup.c",  
        "temp":   "ind/indtemp.c",  
        "load":   "ind/indload.c", 
    }, 
	"tree_patches": {
		"temp": [
			(
				"here->INDdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
				"here->INDdtempGiven;"
			)
		]
	}, 
    "comments": """
Model parameters tc1, tc2, and nt were renamed to model_tc1, model_tc2, 
and model_nt due to name conflicts with instance parameters. 

Alias l for instance parameter inductance was added. 

Parameter ic was removed. Initial conditions should be set via the 
simulator's initial conditions mechanism. 

Opvars v and p cause an internal node to be added to the model. If you 
need them comment out the appropriate section of config and rebuild 
the model. 
""", 
    "va_file": "inductor.va", 
    "va_module": "sp_inductor", 
    # Verilog-A terminal names
    "terminals": [ 
        "pos", 
        "neg", 
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": {}, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": { "branch": "br" }, 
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
        "mod": [ "model", "m", "defs", "sINDmodel" ], 
        "inst": [ "instance", "i", "defs", "sINDinstance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {}, 
    # Model and instance parameters table
    "model_params_table": "INDmPTable", 
    "instance_params_table": "INDpTable", 
	# Ignore C namespace entries
    "ignore" : {
		"state": [
			re.compile("^INDsensxp$"), 
		], 
		"mpar": [
			re.compile("^l$"), 
		], 
		"ipar": [
			re.compile("^sens_.+"), 
			re.compile("^m$"), re.compile("^off$"), 
			re.compile("^ic$"), # No initial condition
			# Comment out if you want opvars for inductor voltage and power
			# Adds an extra internal node to the inductor
			re.compile("^v$"), re.compile("^p$")
		], 
		"inst": [
			re.compile("system_idx")
		]
	}, 
    # Parameter renaming
    "instance_params_rename": {}, 
    "model_params_rename": {
        "tc1": "model_tc1", 
        "tc2": "model_tc2", 
        "nt": "model_nt", 
    }, 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance parameters (replaces a parameter that exists)
    "graft_model_params": {},
    "graft_instance_params": {}, 
    # Graft parameter aliases
    "graft_model_param_aliases": {}, 
    "graft_instance_param_aliases": {
        "l": "inductance"
    }, 
    # Function names
    "instance_param_write_func": "INDparam",
    "model_param_write_func": "INDmParam", 
    "instance_param_read_func": "INDask", 
    "model_param_read_func": "INDmAsk", 
    "setup_func": "INDsetup",
    "temp_func": "INDtemp",
    "load_func": "INDload",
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
        ( "setup", "INDsetup" ), 
        ( "temp", "INDtemp" ), 
        ( "load", "INDload" ), 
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
            i1 0 1 dc=0 ac=1 pulse 0 1 1m 1u 1u 1m 2m
            r1 1 0 r=1
            l1 1 0 l=1m m=3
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
           .model ind sp_inductor
            i1 0 1 dc=0 ac=1 pulse 0 1 1m 1u 1u 1m 2m
            r1 1 0 r=1
            n1 1 0 ind l=1m _mfactor=3
            .control
                pre_osdi inductor.osdi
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
            "scale": ("time", "time"), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
            ]
        }, 
        {	
            # file, plot index
            "file1": ("ac.raw", 0), 
            "file2": ("acva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
            ]
        }, 
        
    ]
}

def prepare(dstl, config):
    # Struct definitions
    dstl.load("ind/inddefs.h", "defs")
    
    # Parameter definitions
    dstl.load("ind/ind.c", "dev")

    # Instance parameter set
    dstl.load("ind/indparam.c", "param")

    # Model parameter set
    dstl.load("ind/indmpar.c", "mparam")

    # Instance parameter get
    dstl.load("ind/indask.c", "ask")

    # Model parameter get
    dstl.load("ind/indmask.c", "mask")

    # Setup 
    dstl.load("ind/indsetup.c", "setup")

    # Temp
    dstl.load("ind/indtemp.c", "temp", tree_patches=[
        (
            "here->INDdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
            "here->INDdtempGiven;"
        )
    ])

    # Load
    dstl.load("ind/indload.c", "load")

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
    # Eliminate assignments to system and system_next_ind instance fields
    sfunc = astlib.func_def(dstl.data["ast"]["setup"], config["setup_func"])
    transform.eliminate_assignments(sfunc, compiler.ccex("here->system"), "_")
    transform.eliminate_assignments(sfunc, compiler.ccex("here->system_next_ind"), "_")
    # Get Lundin() function, transfrom it, and add it to the list of functions
    # that will be dumped in Verilog-A
    lunfunc = astlib.func_def(dstl.data["ast"]["setup"], "Lundin")
    dstl.add_funcdef(lunfunc)
    
    dstl.process_setup()
    
    # Temp function
    dstl.process_temp()

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Remove mutual inductance loop
    transform.remove_loop(lfunc, "mutmodel", 0)
    transform.eliminate_declarations(lfunc, "ktype")
    transform.eliminate_assignments(lfunc, "ktype")
    transform.eliminate_declarations(lfunc, "itype")
    transform.eliminate_assignments(lfunc, "itype")
    transform.eliminate_assignments(lfunc, "mutmodel")
    # Eliminate second inductance loops
    transform.eliminate_loop(lfunc, "model", 1)
    transform.eliminate_loop(lfunc, "here", 1)
    transform.eliminate_assignment(lfunc, "model", 1)
    # Eliminate declaration and assignments to m
    transform.eliminate_declarations(lfunc, "m")
    transform.eliminate_assignments(lfunc, "m")
    # Eliminate scaling with m (assume m is 1)
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))
    dstl.process_load()

    
