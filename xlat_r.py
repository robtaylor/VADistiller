# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Resistor configuration and conversion

import re

from vadistiller import astlib, transform

config = {
	"input_files": {
        # tag: file
        "defs":   "res/resdefs.h", 
        "dev":    "res/res.c",  
        "param":  "res/resparam.c",  
        "mparam": "res/resmpar.c",  
        "ask":    "res/resask.c", 
        "mask":   "res/resmask.c", 
        "setup":  "res/ressetup.c",  
        "temp":   "res/restemp.c",  
        "load":   "res/resload.c", 
    }, 
	"tree_patches": {
		"param": [
			# Small resistance handling - do not allow writing into value->rValue because
			# it gets converted into a Verilog-A parameter which cannot be written. 
			("""
				if (value->rValue >= 0 && value->rValue < RESMIN) {
					fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, RESMIN);
					value->rValue = RESMIN;
				}
				else if (value->rValue < 0 && value->rValue > -RESMIN) {
					fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, -RESMIN);
					value->rValue = -RESMIN;
				}
				here->RESresist = value->rValue;
			""", """
				here->RESresist = value->rValue;
				if (here->RESresist >= 0 && here->RESresist < RESMIN) {
					fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, RESMIN);
					here->RESresist = RESMIN;
				}
				else if (here->RESresist < 0 && here->RESresist > -RESMIN) {
					fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, -RESMIN);
					here->RESresist = -RESMIN;
				}
			""")
		], 
		"load": [
			(
				"here->RESdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
				"here->RESdtempGiven;"
			), 
			# Remove redundant scale defaulting
			(
				"if (!here->RESscaleGiven) here->RESscale = 1;", 
				";"
			)
		]
	}, 
    "comments": """
Model parameters tc1, tc2, tce, w, l, bv_max, and r were renamed to 
model_tc1, model_tc2, model_tce, model_w, model_l, model_bv_max, and model_r 
due to name conflicts with instance parameters. 
""", 
    "va_file": "resistor.va", 
    "va_module": "sp_resistor", 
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
        "mod": [ "model", "m", "defs", "RESmodel" ], 
        "inst": [ "instance", "i", "defs", "RESinstance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {}, 
    # Model and instance parameters table
    "model_params_table": "RESmPTable", 
    "instance_params_table": "RESpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "ipar": [
            re.compile("^sens_.+"), 
            re.compile("^ac$"), # Ignore ac resistance value (not supported by Verilog-A)
            re.compile("^m$"), re.compile("^off$"), 
        ], 
        "mod": [
            re.compile("^model$")
        ], 
        "inst": [
            re.compile("^RESacConduct$")
        ]
    },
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
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance parameters (replaces a parameter that exists)
    "graft_model_params": {},
    "graft_instance_params": {}, 
    # Function names
    "instance_param_write_func": "RESparam",
    "model_param_write_func": "RESmParam", 
    "instance_param_read_func": "RESask", 
    "model_param_read_func": "RESmodAsk", 
    "setup_func": "RESsetup",
    "temp_func": "REStemp",
    "load_func": "RESload",
    "noise_func": "RESnoise",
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
        ( "setup", "RESsetup" ), 
        ( "temp", "REStemp" ), 
        ( "load", "RESload" ), 
        ( "noise", "RESnoise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {}, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {}, 
}

# Ngspice OSDI instances: $mfactor is renamed to _mfactor
# If the instance does not have a parameter named m, 
# an alias named m is added for _mfactor. 
validation = {
    "files": {
        "dc.cir": """
            * DC validation
            .model res r kf=1e-14 af=1
            v1 1 0 dc=1 ac=1
            r1 1 2 res r=1k m=5
            r2 2 3 r=0.5k noisy=0 m=5
            r3 3 0 r=0.5k noisy=0 m=5
            .control
                set filetype=binary
                dc v1 -1 1 0.1		
                write dc.raw
                ac dec 10 1 1g
                write ac.raw
                noise v(3) v1 dec 10 0.1 1g 1
                setplot noise1
                write noise.raw
            .endc
            .end
        """, 
        "dcva.cir": """
           * DC validation - Verilog-A
           .model res sp_resistor kf=1e-14 af=1
            v1 1 0 dc=1 ac=1
            n1 1 2 res r=1k _mfactor=5
            r2 2 3 r=0.5k noisy=0 m=5
            r3 3 0 r=0.5k noisy=0 m=5
            .control
                pre_osdi resistor.osdi
                dc v1 -1 1 0.1		
                set filetype=binary
                write dcva.raw
                ac dec 10 1 1g
                write acva.raw
                noise v(3) v1 dec 10 0.1 1g 1
                setplot noise1
                write noiseva.raw
            .endc
            .end
        """, 
    }, 
    "run": [
        ["$(NGSPICE)", "-b", "dc.cir"], 
        ["$(NGSPICE)", "-b", "dcva.cir"], 
    ], 
    "reltol": 1e-3, 
    "check": [
        {	
            # file, plot index
            "file1": ("dc.raw", 0), 
            "file2": ("dcva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
                ("v(2)", "v(2)", 1e-6), 
                ("v(3)", "v(3)", 1e-6), 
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
                ("v(3)", "v(3)", 1e-6), 
                ("i(v1)", "i(v1)", 1e-12), 
            ]
        },
        {
            "file1": ("noise.raw", 0), 
            "file2": ("noiseva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_r1_thermal", "onoise_n1_thermal", 1e-60), 
                ("onoise_r1_1overf", "onoise_n1_flicker", 1e-60), 
                ("onoise_r1", "onoise_n1", 1e-60), 
            ]
        } 
    ]
}

def prepare(dstl, config):
    # Struct definitions
    dstl.load("res/resdefs.h", "defs")
    
    # Parameter definitions
    dstl.load("res/res.c", "dev")

    # Instance parameter set
    dstl.load("res/resparam.c", "param", tree_patches=[
        # Small resistance handling - do not allow writing into value->rValue because
        # it gets converted into a Verilog-A parameter which cannot be written. 
        ("""
            if (value->rValue >= 0 && value->rValue < RESMIN) {
                fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, RESMIN);
                value->rValue = RESMIN;
            }
            else if (value->rValue < 0 && value->rValue > -RESMIN) {
                fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, -RESMIN);
                value->rValue = -RESMIN;
            }
            here->RESresist = value->rValue;
        """, """
            here->RESresist = value->rValue;
            if (here->RESresist >= 0 && here->RESresist < RESMIN) {
                fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, RESMIN);
                here->RESresist = RESMIN;
            }
            else if (here->RESresist < 0 && here->RESresist > -RESMIN) {
                fprintf(stderr, "Warning: Value of resistor %s is too small, set to %e\\n", here->gen.GENname, -RESMIN);
                here->RESresist = -RESMIN;
            }
        """)
    ])

    # Model parameter set
    dstl.load("res/resmpar.c", "mparam")

    # Instance parameter get
    dstl.load("res/resask.c", "ask")

    # Model parameter get
    dstl.load("res/resmask.c", "mask")

    # Setup 
    dstl.load("res/ressetup.c", "setup")

    # Temp
    dstl.load("res/restemp.c", "temp", tree_patches=[
        (
            "here->RESdtempGiven && ckt->CKTcurJob && ckt->CKTcurJob->JOBtype != 9;", 
            "here->RESdtempGiven;"
        ), 
        # Remove redundant scale defaulting
        (
            "if (!here->RESscaleGiven) here->RESscale = 1;", 
            ";"
        )
    ])

    # Load
    dstl.load("res/resload.c", "load")

    # Noise
    dstl.load("res/resnoise.c", "noise")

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
    # Inline RESupdate_conduct()
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])
    tupd = astlib.func_def(dstl.data["ast"]["temp"], "RESupdate_conduct")
    transform.inline_function(tupd, tfunc)
    # Process
    dstl.process_temp()
    
    # Load function
    dstl.process_load()

    # Noise function
    dstl.process_noise()
    
