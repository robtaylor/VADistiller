# JFET configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

common = importlib.import_module("xlat_cfg")

config = {
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NJF (1) o PJF (-1). 

Opvars id, is, ig, and igd were renamed to i_d, i_s, i_g, and i_gd 
due to a conflict between is and model parameter is. To keep names 
consistent all current opvars were renamed. 

Parameters ic, ic-vds, and ic-vgs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 
""", 
    "va_file": "jfet.va", 
    "va_module": "sp_jfet", 
    # Verilog-A terminal names
    "terminals": [ 
        "d", 
        "g", 
        "s"
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "drain": "d_int", 
        "source": "s_int"
    }, 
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
    # Model and instance structure name
    "model_struct": "JFETmodel", 
    "instance_struct": "JFETinstance", 
    # Model and instance parameters table
    "model_params_table": "JFETmPTable", 
    "instance_params_table": "JFETpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            re.compile("^DIOsen.*$"), 
        ], 
        "mpar": [
            re.compile("^njf$"), 
            re.compile("^pjf$"), 
            # Comment out if you want to have an opvar for series conductance
            # re.compile("^gd$"), 
            # re.compile("^gs$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^ic-"), re.compile("^ic$"), # No initial condition
            re.compile("^.*-node$"), # Nodes cannot be accessed
            
        ]+([
            # Opvars that might add implicit equations
            re.compile("^i_g$"), re.compile("^i_d$"), 
            re.compile("^i_s$"), re.compile("^i_gd$"), 
            re.compile("^p$"), 
        ] if common.config["opvars_intnodes"]==False else []), 
        "inst": [
        ], 
        "temp": [
        ], 
        "load": [
            re.compile("^m$"), 
            re.compile("^delvgs$"), 
            re.compile("^delvgd$"), 
            re.compile("^delvds$"), 
            re.compile("^cghat$"), 
            re.compile("^cdhat$"), 
        ],
        "noise": [
            re.compile("^tempOnoise$"), 
            re.compile("^tempInoise$"), 
            re.compile("^i$"), 
        ]
    }, 
    # Parameter renaming
    "instance_params_rename": {
        "id": "i_d",
        "is": "i_s",
        "ig": "i_g",
        "igd": "i_gd",
    }, 
    "model_params_rename": {}, 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance structure fields (replaces a field that exists)
    "graft_model_fields": [
        # JFETtype was removed when we ignored njf and pjf parameters
        ("int", "JFETtype"), 
    ], 
    "graft_instance_fields": [
        ("double", "JFETdcCurrent"), 
    ], 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "N-type (1) or P-type (-1)", 
            "type": "int", 
            "opvar": False, 
            "default": "1",
            "member_name" : "JFETtype", 
            "vascript": "JFETtype = type;", 
        }, 
    },
    "graft_instance_params": {
        # There is an ugly kludge in jfetload.c 
        # During small-signal analysis initialization the capacitances cgs and cgd 
        # are stored in the state vector entries for qgs and qgd. 
        # Some people really do not know when memory savings become liabilities. 
        # We fix the instance parameter retrieval code here.
        # It obtains the capacitances from load function's local variables. 
        "cqgs": {
        	"vascript": "cqgs = [#load,0,capgs#];"
        }, 
        "cqgd": {
        	"vascript": "cqgd = [#load,0,capgd#];"
        }, 
    }, 
    # Function names
    "instance_param_write_func": "JFETparam",
    "model_param_write_func": "JFETmParam", 
    "instance_param_read_func": "JFETask", 
    "model_param_read_func": "JFETmAsk", 
    "setup_func": "JFETsetup", 
    "temp_func": "JFETtemp", 
    "load_func": "JFETload", 
    "noise_func": "JFETnoise", 
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlim, 
        valimit.DEVfetlim
    ], 
    # Do not tag reactive part of model
    "tag_react_model": False, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(a_int,c) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,JFETvgs#] = [#mod,JFETtype#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,JFETvgd#] = [#mod,JFETtype#] * $limit(V(g, d_int), DEVlimitOldGet);
        """, 
        # Stores the new state of v(a_int,c) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vgs#] = -1;
    [#load,0,vgd#] = -1;
end
[#load,0,vgs#] = [#mod,JFETtype#] * $limit(V(g, s_int), DEVlimitNewSet, [#mod,JFETtype#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vgd#] = [#mod,JFETtype#] * $limit(V(g, d_int), DEVlimitNewSet, [#mod,JFETtype#] * [#load,0,vgd#], [#load,0,limited#]);
        """, 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "JFETsetup" ), 
        ( "temp", "JFETtemp" ), 
        ( "load", "JFETload" ), 
        ( "noise", "JFETnoise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {}, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {
        # ("CKTgmin", "lconst"), 
    }, 
}

validation = {
    "files": {
        "test.cir": """
            * DC
            .model nf njf vt0=-4 beta=1m lambda=0.05 cgs=10p cgd=20p
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                set filetype=binary
                dc vgs -4 1 1 vds -1 5 0.1
                write dc.raw
                *rusage all
            .endc
            .end
        """, 
        "testva.cir": """
           * DC - Verilog-A
           .model nf sp_jfet type=1 vt0=-4 beta=1m lambda=0.05 cgs=10p cgd=20p
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                pre_osdi jfet.osdi
                set filetype=binary
                dc vgs -4 1 1 vds -1 5 0.1
                write dcva.raw
                *rusage all
            .endc
            .end
        """, 
        "testreac.cir": """
            * AC, transient, noise
            .model nf njf vt0=-4 beta=1m lambda=0.05 cgs=10p cgd=20p
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vdd 1 0 dc=10
            r1
            .control
                set filetype=binary
                dc vgs -4 1 1 vds -1 5 0.1
                write dc.raw
                *rusage all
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
            # file, plot index, optional scale
            "file1": ("dc.raw", 0), 
            "file2": ("dcva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("i(vds)", "i(vds)", 1e-12), 
                ("i(vgs)", "i(vgs)", 1e-12), 
            ]
        }, 
    ]
}


def prepare(dstl, config):
    # Struct definitions
    dstl.load("jfet/jfetdefs.h", "defs")
    dstl.process_structs()

    # Parameter definitions
    dstl.load("jfet/jfet.c", "dev")

    # Instance parameter set
    dstl.load("jfet/jfetpar.c", "param")

    # Model parameter set
    dstl.load("jfet/jfetmpar.c", "mparam")

    # Instance parameter get
    dstl.load("jfet/jfetask.c", "ask")

    # Model parameter get
    dstl.load("jfet/jfetmask.c", "mask")

    # Setup 
    dstl.load("jfet/jfetset.c", "setup")

    # Temp
    dstl.load("jfet/jfettemp.c", "temp")

    # Load
    dstl.load("jfet/jfetload.c", "load", tree_patches=[
        # Probably a bug that survived 30+ years
        (
            "(!(ckt->CKTmode & MODEINITFIX)) | (!(ckt->CKTmode & MODEUIC));", 
            "(!(ckt->CKTmode & MODEINITFIX)) || (!(ckt->CKTmode & MODEUIC));", 
        ), 
        # Store DC current separately before capacitive current is added to it
        # We need it in noise analysis
        (
            "cd=cd-*(ckt->CKTstate0 + here->JFETcqgd);", 
            "here->JFETdcCurrent=cd; cd=cd-*(ckt->CKTstate0 + here->JFETcqgd);"
        ), 
    ])

    # Noise
    dstl.load("jfet/jfetnoi.c", "noise", tree_patches=[
        # Use JFETdcCurrent grafted field instead of DIOcurrent state 
        # to get the resistive part of the current 
        (
            "*(ckt->CKTstate0 + inst->JFETcd);", 
            "inst->JFETdcCurrent;"
        ), 
    ] if common.config["simplified_noise"]==True else [])


def convert(dstl, config):
    # Process parameters
    dstl.process_parameters()

    # Map nams to Verilog-A
    dstl.map_names_to_verilog_a()

    # Setup function
    # Remove self-heating references
    sfunc = astlib.func_def(dstl.data["ast"]["setup"], config["setup_func"])
    # Process it
    dstl.process_setup()
    
    # Temp function
    dstl.process_temp()
    
    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))
    # Process it
    dstl.process_load()
    
    # Noise function
    dstl.process_noise()
    