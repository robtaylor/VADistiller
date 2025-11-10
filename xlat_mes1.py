# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# MESFET level 1 configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

def config(**kwargs):
    return {
	# Input files
	"input_files": {
        # tag: file
        "defs":   "mes/mesdefs.h", 
        "dev":    "mes/mes.c",  
        "param":  "mes/mesparam.c",  
        "mparam": "mes/mesmpar.c",  
        "ask":    "mes/mesask.c", 
        "mask":   "mes/mesmask.c", 
        "setup":  "mes/messetup.c",  
        "temp":   "mes/mestemp.c",  
        "load":   "mes/mesload.c", 
		"noise":  "mes/mesnoise.c", 
    }, 
	# Tree patches applied to loaded files
	"tree_patches": {
		"load": [
			# Store DC current separately before capacitive current is added to it
			# We need it in noise analysis
			(
				"cd=cd-*(ckt->CKTstate0 + here->MEScqgd);", 
				"here->MESdcCurrent=cd; cd=cd-*(ckt->CKTstate0 + here->MEScqgd);"
			), 
            (
"""
                qgga = qggnew(vgs,vgd,phib,vcap,vto,czgs,czgd,&cgsna,&cgdna);
                qggb = qggnew(vgs1,vgd,phib,vcap,vto,czgs,czgd,&cgsnb,&cgdnb);
                qggc = qggnew(vgs,vgd1,phib,vcap,vto,czgs,czgd,&cgsnc,&cgdnc);
                qggd = qggnew(vgs1,vgd1,phib,vcap,vto,czgs,czgd,&cgsnd,&cgdnd);

                if(ckt->CKTmode & MODEINITTRAN) {
                    *(ckt->CKTstate1 + here->MESqgs) = qgga;
                    *(ckt->CKTstate1 + here->MESqgd) = qgga;
                }
                *(ckt->CKTstate0+here->MESqgs) = *(ckt->CKTstate1+here->MESqgs)
                        + 0.5 * (qgga-qggb + qggc-qggd);
                *(ckt->CKTstate0+here->MESqgd) = *(ckt->CKTstate1+here->MESqgd)
                        + 0.5 * (qgga-qggc + qggb-qggd);
                capgs = cgsna;
                capgd = cgdna;
""", 
"""
                qgga = qggnew(vgs,vgd,phib,vcap,vto,czgs,czgd,cgsna,cgdna);
                capgs = cgsna;
                capgd = cgdna;
"""         
            ), 
		], 
		"noise": [
			# Use MESdcCurrent grafted field instead of DIOcurrent state 
			# to get the resistive part of the current 
			(
				"*(ckt->CKTstate0 + inst->MEScd);", 
				"inst->MESdcCurrent;"
			), 
		] if kwargs["simplified_noise"]==True else []
	}, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NJF (1) or PJF (-1). 

Output variables cg, cd, cgd, and is were renamed to i_g, i_d, i_gd, 
and i_s due to a conflict of cgd and is with model parameters. 
To keep names consistent all current output variables were renamed. 

Parameters ic, ic-vds, and ic-vgs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 
""", 
    "va_file": "mes1.va", 
    "va_module": "sp_mes1", 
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
    # Data structures
	"structures": {
        # cname: name, VA disambiguation prefix, tag, struct name
        "mod": [ "model", "m", "defs", "MESmodel" ], 
        "inst": [ "instance", "i", "defs", "MESinstance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {
        "mod": [
			# MEStype was removed when we ignored njf and pjf parameters
			("int", "MEStype"), 
		], 
    	"inst": [
			("double", "MESdcCurrent"), 
		], 
        "load": [
            # ddt(v) normalization
            ("double", ("vcnorm", 0)), 
        ]
    }, 
    # Model and instance parameters table
    "model_params_table": "MESmPTable", 
    "instance_params_table": "MESpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [], 
        "mpar": [
            re.compile("^nmf$"), 
            re.compile("^pmf$"), 
            # Comment out if you want to have an output variable for series conductance
            # re.compile("^gd$"), 
            # re.compile("^gs$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^icv"), re.compile("^ic$"), # No initial condition
            re.compile("^.*node$"), # Nodes cannot be accessed
            
        ]+([
            # Output variables that might add implicit equations
            re.compile("^i_g$"), re.compile("^i_d$"), 
            re.compile("^i_s$"), re.compile("^i_gd$"), 
            re.compile("^p$"), 
        ] if kwargs["outvars_intnodes"]==False else []), 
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
        ]
    }, 
    # Parameter renaming
    "instance_params_rename": {
        "cd": "i_d",
        "cg": "i_g",
        "cgd": "i_gd",
        "is": "i_s"
    }, 
    "model_params_rename": {}, 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "N-type (1) or P-type (-1)", 
            "type": "int", 
            "outvar": False, 
            "default": "1",
            "member_name" : "MEStype", 
            "vascript": "MEStype = type;", 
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
    "instance_param_write_func": "MESparam",
    "model_param_write_func": "MESmParam", 
    "instance_param_read_func": "MESask", 
    "model_param_read_func": "MESmAsk", 
    "setup_func": "MESsetup", 
    "temp_func": "MEStemp", 
    "load_func": "MESload", 
    "noise_func": "MESnoise", 
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlim, 
        valimit.DEVfetlim
    ], 
    # Do not tag reactive part of model
    "tag_react_model": True, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(g, s_int) and V(g, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,MESvgs#] = [#mod,MEStype#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,MESvgd#] = [#mod,MEStype#] * $limit(V(g, d_int), DEVlimitOldGet);
        """, 
        # Stores the new state of V(g, s_int) and V(g, d_int) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vgs#] = -1;
    [#load,0,vgd#] = -1;
end
[#load,0,vgs#] = [#mod,MEStype#] * $limit(V(g, s_int), DEVlimitNewSet, [#mod,MEStype#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vgd#] = [#mod,MEStype#] * $limit(V(g, d_int), DEVlimitNewSet, [#mod,MEStype#] * [#load,0,vgd#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_REACT_BEFORE": """
[#load,0,vcnorm#] = cgs * area;
if ([#load,0,vcnorm#]<=0) begin
    [#load,0,vcnorm#] = cgd * area;
end
if ([#load,0,vcnorm#]<=0) begin
    [#load,0,vcnorm#] = 1;
end
        """, 
        "PLACEHOLDER_REACT_AFTER": "", 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "MESsetup" ), 
        ( "temp", "MEStemp" ), 
        ( "load", "MESload" ), 
        ( "noise", "MESnoise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {}, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {
        # ("CKTgmin", "lconst"), 
    }, 
    # Numerical integration of the form c*ddt(v)
    "numint_cddt": {
        # proportionality variable: variable to which ddt is applied, 
        # i.e. capacitance variable: voltage variable
        # The proportionality variable and the variable to which ddt is applied 
        # are given as a tuple of the form 
        #   (namespace, name) for ordinary namespace members or 
        #   (namespace, name, index) for local variables
        # can also be an expression (will be compiled before comparison)
        ("load", "capgs", 0): (("load", "vgs", 0), ("load", "vcnorm", 0), ("load", "vcnorm", 0), False), 
        ("load", "capgd", 0): (("load", "vgd", 0), ("load", "vcnorm", 0), ("load", "vcnorm", 0), False), 
    }, 
    # Jacobian terms to ignore (not removed from residuals)
    "exclude_jacobian_terms" : [], 
    # Jacobian terms that will be considered linear (added to residuals)
    "linear_jacobian_terms" : [
        ("load", "gdpr", 0), 
        ("load", "gspr", 0), 
    ], 
    # Noise source merging (name, type)
    # Type can be either flicker or white. 
    "merge_noise": {},
}

validation = {
    "files": {
        "testn.cir": """
            * DC
            .model nf nmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p
            z1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds -1 5 0.1 vgs -1.75 0.25 0.25
                write dcn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .model nf sp_mes1 type=1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                dc vds -1 5 0.1 vgs -1.75 0.25 0.25
                write dcnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .model nf pmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p
            z1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 1 -5 -0.1 vgs 1.75 -1 -0.25
                write dcp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .model nf sp_mes1 type=-1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                dc vds 1 -5 -0.1 vgs 1.75 -1 -0.25
                write dcpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .model nf nmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 1 d 2k
            z1 d g s nf m=2 area=3
            rs s 0 1k
            rg g 0 1meg
            c1 in g 1u
            cblk s 0 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trann.raw
                ac dec 50 0.1 1g
                write acn.raw
                noise v(d) vin dec 50 1 1g 1
                setplot previous
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .model nf sp_mes1 type=1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 1 d 2k
            n1 d g s nf _mfactor=2 area=3 
            rs s 0 1k
            rg g 0 1meg
            c1 in g 1u
            cblk s 0 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trannva.raw
                ac dec 50 0.1 1g
                write acnva.raw
                noise v(d) vin dec 50 1 1g 1
                setplot previous
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .model pf pmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 0 d 2k
            z1 d g s pf m=2 area=3
            rs s 1 1k
            rg g 1 1meg
            c1 in g 1u
            cblk s 1 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranp.raw
                ac dec 50 0.1 1g
                write acp.raw
                noise v(d) vin dec 50 1 1g 1
                setplot previous
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .model pf sp_mes1 type=-1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 0 d 2k
            n1 d g s pf _mfactor=2 area=3 
            rs s 1 1k
            rg g 1 1meg
            c1 in g 1u
            cblk s 1 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranpva.raw
                ac dec 50 0.1 1g
                write acpva.raw
                noise v(d) vin dec 50 1 1g 1
                setplot previous
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testninv.cir": """
            * Inverter
            .model nf nmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 1 d 2k
            z1 d g 0 nf m=2 area=3
            vin in 0 pulse -2 0 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-7 itl4=50 vntol=1e-7
            .control
                set filetype=binary
                tran 0.1n 5u 0 0.1n uic
                write traninvn.raw
                *rusage all
            .endc
            .end
        """, 
        "testninvva.cir": """
            * Inverter - Verilog-A
            .model nf sp_mes1 type=1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 1 d 2k
            n1 d g 0 nf _mfactor=2 area=3
            vin in 0 pulse -2 0 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-7 itl4=50 vntol=1e-7
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                tran 0.1n 5u 0 0.1n uic
                write traninvnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinv.cir": """
            * Inverter
            .model pf pmf rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 0 d 2k
            z1 d g 1 pf m=2 area=3
            vin in 0 pulse 5 7 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=0.5e-7 itl4=50 vntol=1e-7
            .control
                set filetype=binary
                tran 0.1n 5u 0 0.1n uic
                write traninvp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinvva.cir": """
            * Inverter - Verilog-A
            .model pf sp_mes1 type=-1 rd=46 rs=46 vt0=-1.5 lambda=0.03 alpha=3 beta=1.4e-3 cgs=1p cgd=2p kf=1e-14 af=1
            vdd 1 0 dc 5
            rd 0 d 2k
            n1 d g 1 pf _mfactor=2 area=3
            vin in 0 pulse 5 7 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=0.5e-7 itl4=50 vntol=1e-7
            .control
                pre_osdi mes1.osdi
                set filetype=binary
                tran 0.1n 5u 0 0.1n uic
                write traninvpva.raw
                *rusage all
            .endc
            .end
        """, 
    }, 
    "run": [
        ["$(NGSPICE)", "-b", "testn.cir"], 
        ["$(NGSPICE)", "-b", "testnva.cir"], 
        ["$(NGSPICE)", "-b", "testp.cir"], 
        ["$(NGSPICE)", "-b", "testpva.cir"], 
        ["$(NGSPICE)", "-b", "testnamp.cir"], 
        ["$(NGSPICE)", "-b", "testnampva.cir"], 
        ["$(NGSPICE)", "-b", "testpamp.cir"], 
        ["$(NGSPICE)", "-b", "testpampva.cir"], 
        ["$(NGSPICE)", "-b", "testninv.cir"], 
        ["$(NGSPICE)", "-b", "testninvva.cir"], 
        ["$(NGSPICE)", "-b", "testpinv.cir"], 
        ["$(NGSPICE)", "-b", "testpinvva.cir"], 
    ], 
    "reltol": 1e-3, 
    "check": [
        {	
            # file, plot index, optional scale
            "file1": ("dcn.raw", 0), 
            "file2": ("dcnva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("i(vds)", "i(vds)", 1e-12), 
                ("i(vgs)", "i(vgs)", 1e-12), 
            ]
        }, 
        {	
            "file1": ("dcp.raw", 0), 
            "file2": ("dcpva.raw", 0), 
            "vectors": [ 
                ("i(vds)", "i(vds)", 1e-12), 
                ("i(vgs)", "i(vgs)", 1e-12), 
            ]
        }, 
        {	
            "file1": ("trann.raw", 0, "time"), 
            "file2": ("trannva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("acn.raw", 0), 
            "file2": ("acnva.raw", 0), 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisen.raw", 0), 
            "file2": ("noisenva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_z1", "onoise_n1", 1e-60), 
                ("onoise_z1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_z1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_z1_id", "onoise_n1_id", 1e-60), 
                ("onoise_z1_1overf", "onoise_n1_flicker", 1e-60), 
            ]
        },
        {	
            "file1": ("tranp.raw", 0, "time"), 
            "file2": ("tranpva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("acp.raw", 0), 
            "file2": ("acpva.raw", 0), 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisep.raw", 0), 
            "file2": ("noisepva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_z1", "onoise_n1", 1e-60), 
                ("onoise_z1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_z1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_z1_id", "onoise_n1_id", 1e-60), 
                ("onoise_z1_1overf", "onoise_n1_flicker", 1e-60), 
            ]
        },
        {	
            # Mostly good match, but some spikes are outside default vntol=1e-6, abstol=1e-12. 
            # Uses global reference for reltol. 
            "file1": ("traninvn.raw", 0, "time"), 
            "file2": ("traninvnva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6, {"tolref": "global"}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global"}), 
            ]
        },
        {	
            # Mostly good match, but some spikes are outside default vntol=1e-6, abstol=1e-12. 
            # Uses global reference for reltol. 
            "file1": ("traninvp.raw", 0, "time"), 
            "file2": ("traninvpva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(d)", "v(d)", 1e-6, {"tolref": "global"}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global"}), 
            ]
        },
    ]
}

def customize(dstl, config):
    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))

    # Eliminate assignments to vgs1, vgd1
    transform.eliminate_assignments(lfunc, "vgs1")
    transform.eliminate_assignments(lfunc, "vgd1")
    
    # Get qgg() function, transfrom it, and add it to the list of functions
    # that will be dumped in Verilog-A
    qgg = astlib.func_def(dstl.data["ast"]["load"], "qggnew")
    dstl.add_funcdef(qgg)
    