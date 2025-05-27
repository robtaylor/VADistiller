# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# JFET level 2 configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

common = importlib.import_module("xlat_cfg")

config = {
	# Input files
	"input_files": {
        # tag: file
        "psmodel": "jfet2/psmodel.c", 
        "defs":    "jfet2/jfet2defs.h", 
        "dev":     "jfet2/jfet2.c",  
        "param":   "jfet2/jfet2par.c",  
        "mparam":  "jfet2/jfet2mpar.c",  
        "ask":     "jfet2/jfet2ask.c", 
        "mask":    "jfet2/jfet2mask.c", 
        "setup":   "jfet2/jfet2set.c",  
        "temp":    "jfet2/jfet2temp.c",  
        "load":    "jfet2/jfet2load.c", 
		"noise":   "jfet2/jfet2noi.c", 
    }, 
	# Tree patches applied to loaded files
	"tree_patches": {
		"load": [
			# Probably a bug that survived 30+ years
			(
				"(!(ckt->CKTmode & MODEINITFIX)) | (!(ckt->CKTmode & MODEUIC));", 
				"(!(ckt->CKTmode & MODEINITFIX)) || (!(ckt->CKTmode & MODEUIC));", 
			), 
			# TODO: Store DC current separately before capacitive current is added to it
			# We need it in noise analysis
			(
				"cd=cd-*(ckt->CKTstate0 + here->JFETcqgd);", 
				"here->JFETdcCurrent=cd; cd=cd-*(ckt->CKTstate0 + here->JFETcqgd);"
			), 
            # Join two PSids() calls into one
            (
"""
            if (vds < 0.0) {
               cd = -PSids(ckt, model, here, vgd, vgs,
                            &cgd, &cg, &ggd, &ggs, &gm, &gds);
               gds += gm;
               gm  = -gm;
            } else {
               cd =  PSids(ckt, model, here, vgs, vgd, 
                            &cg, &cgd, &ggs, &ggd, &gm, &gds);
            }
""", 
"""
            if (vds < 0) {
                vgsin = vgd;
                vgdin = vgs;
            } else {
                vgsin = vgs;
                vgdin = vgd;
            }
            cd = PSids(ckt, model, here, vgsin, vgdin, &cg, &cgd, &ggs, &ggd, &gm, &gds);
            if (vds < 0.0) {
               cd = -cd;
               gds += gm;
               gm  = -gm;
            }
"""
            ), 
		], 
        "psmodel": [
            # Remove declaration of stepofour
            (
                "double stepofour = STEP * FOURTH;", 
                ";"
            ), 
            # Remove numerical averaging of vgs and vgd, use results from builtin nodes
            (
"""
            if(TRAN_ANAL) {
                double taug = TAUG;
                h = taug/(taug + stepofour);  h*=h; h*=h; /*4th power*/
                VGDTRAP_NOW = vgdtrap = h*VGDTRAP_BEFORE + (1-h) * vgd;
                VGSTRAP_NOW = vgstrap = h*VGSTRAP_BEFORE + (1-h) * vgs;
            } else {
                h = 0;
                VGDTRAP_NOW = vgdtrap = vgd;
                VGSTRAP_NOW = vgstrap = vgs;
            }
""",
"""
            if (TAUG==0) {
                vgdtrap = vgd;
                vgstrap = vgs;
            } else {
                vgdtrap = V(vgd_avg);
                vgstrap = V(vgs_avg);
            }
"""
            ), 
            # Remove numerical averaging of power
            (
"""
            if(TRAN_ANAL) {
                double taud = TAUD;
                h = taud/(taud + stepofour);    h*=h; h*=h;
                POWR_NOW = pAverage = h*POWR_BEFORE + (1-h)*vdst*idrain;
            } else {
                POWR_NOW = POWR_BEFORE = pAverage = vdst*idrain;  h = 0;
            }
""", 
"""         
            if (TAUD==0) {
                pAverage = vdst*idrain;
            } else {
                pAverage = V(p_avg);
            
            }
"""
            ), 
            # Get rid of (double) casts
            ("(double)ALPHA;", "ALPHA;"), 
            ("(double)D3;", "D3;"), 
            ("(double)ZA;", "ZA;"), 
            ("(double)XI_WOO;", "XI_WOO;"), 
            # gm, gds, remove anything that has to do with h (set h=0) or states
            (
"""            
            gds += gm*(arg = h*gam + (1-h)*(HFe1*dvgs-HFg2*dvgd+2*LFg2*vgdtrap-LFg1*vgstrap+LFg));
            gm *= 1 - h*eta + (1-h)*(HFe2*dvgs -HFg1*dvgd + LFg1*vgdtrap) - arg;
""", 
"""            
            gds += gm*(arg = (HFe1*dvgs-HFg2*dvgd+2*LFg2*vgdtrap-LFg1*vgstrap+LFg));
            gm *= 1 + (HFe2*dvgs -HFg1*dvgd + LFg1*vgdtrap) - arg;
"""
            ),
            # Gm, Gds, remove h (h=0)
            (
"""
            *Gm  = gm * (arg = (h*delta*POWR_BEFORE + 1)/pfac/pfac);
            *Gds = gds * arg - (1-h) * delta*idrain*idrain;
""", 
"""
            *Gm  = gm * (arg = 1/pfac/pfac);
            *Gds = gds * arg - delta*idrain*idrain;
"""
            ), 
        ], 
		"noise": [
			# TODO: Use JFETdcCurrent grafted field instead of DIOcurrent state 
			# to get the resistive part of the current 
			(
				"*(ckt->CKTstate0 + inst->JFETcd);", 
				"inst->JFETdcCurrent;"
			), 
		] if common.config["simplified_noise"]==True else []
	}, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NJF (1) or   PJF (-1). 

Opvars id, is, ig, and igd were renamed to i_d, i_s, i_g, and i_gd 
due to a conflict between is and model parameter is. To keep names 
consistent all current opvars were renamed. 

Parameters ic, ic-vds, and ic-vgs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 
""", 
    "va_file": "jfet2.va", 
    "va_module": "sp_jfet2", 
    # Verilog-A terminal names
    "terminals": [ 
        "d", 
        "g", 
        "s"
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "drain": "d_int", 
        "source": "s_int", 
        "vgs_avg": "vgs_avg", 
        "vds_avg": "vds_avg", 
        "p_avg": "p_avg", 
    }, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": {}, 
    # Grafted internal nodes, a set with entries of the form
    # (Verilog-A node name, node field name)
    "graft_internals": {
        # Internal node for averaging vgs, vds, and power
        ("vgs_avg", None), 
        ("vds_avg", None), 
        ("p_avg", None), 
    },
    # Grafted matrix entries, dictionary of the form
    # matrix_entry_field : (node1_field, node2_field)
    "graft_matrix_entries": {}, 
    # Verilog-A names of terminals that should be grounded if not connected
    "ground_unconnected_terminals": [], 
    # Data structures
	"structures": {
        # cname: name, VA disambiguation prefix, tag, struct name
        "mod": [ "model", "m", "defs", "JFET2model" ], 
        "inst": [ "instance", "i", "defs", "JFET2instance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {
        "mod": [
			# JFETtype was removed when we ignored njf and pjf parameters
			("int", "JFET2type"), 
		], 
    	"inst": [
			("double", "JFET2dcCurrent"), 
		], 
        "load": [
            # Need this for unifying the two calls to PSids()
            ("double", ("vgsin", 0)), 
            ("double", ("vgdin", 0))
        ]
    }, 
    # Model and instance parameters table
    "model_params_table": "JFET2mPTable", 
    "instance_params_table": "JFET2pTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [], 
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
    "instance_param_write_func": "JFET2param",
    "model_param_write_func": "JFET2mParam", 
    "instance_param_read_func": "JFET2ask", 
    "model_param_read_func": "JFET2mAsk", 
    "setup_func": "JFET2setup", 
    "temp_func": "JFET2temp", 
    "load_func": "JFET2load", 
    "noise_func": "JFET2noise", 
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
        # Retrieves the previous state of V(g, s_int) and V(g, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,JFETvgs#] = [#mod,JFETtype#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,JFETvgd#] = [#mod,JFETtype#] * $limit(V(g, d_int), DEVlimitOldGet);
        """, 
        # Stores the new state of V(g, s_int) and V(g, d_int) for limiting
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
        ( "setup", "JFET2setup" ), 
        ( "temp", "JFET2temp" ), 
        ( "load", "JFET2load" ), 
        ( "noise", "JFET2noise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {
        # Ground vds_avg and vgs_avg if taug is 0
        # Ground p_avg if taud is 0
        ( "setup", "JFET2setup" ): """
if (taug==0) begin
  V(vgs_avg) <+ 0;
  V(vds_avg) <+ 0;
end
if (taud==0) begin
  V(p_avg) <+ 0;
end
        """, 
        ( "load", "JFET2load" ): 
"""
//
// Averaging of vgs, vds, and power
//
// vgsin and vgdin account for vds polarity, computed before PSids() is called
I(vgs_avg) <+ V(vgs_avg) + [#ipar,taug#] * ddt(V(vgs_avg)) - [#load,0,vgsin#];
I(vgd_avg) <+ V(vgd_avg) + [#ipar,taug#] * ddt(V(vgd_avg)) - [#load,0,vgdin#];
// Negative vds means negative cd, so the power is always positive
I(p_avg) <+ V(p_avg) + [#ipar,taud#] * ddt(V(p_avg)) - [#load,0,cd#]*[#load,0,vds#];
//
// End of averaging
//
""",
    }, 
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
        # TODO: what of capgs, capgd is 0
        ("load", "capgs", 0): (("load", "vgs", 0), ("mod", "JFET2capgs"), ("mod", "JFET2capgs")), 
        ("load", "capgd", 0): (("load", "vgd", 0), ("mod", "JFET2capgd"), ("mod", "JFET2capgd")), 
    }, 
    # Noise source merging (name, type)
    # Type can be either flicker or white. 
    "merge_noise": {
        "id": "white", 
    },
}

validation = {
    "files": {
        "testn.cir": """
            * DC
            .model nf njf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                set filetype=binary
                dc vgs -4 1 1 vds -1 5 0.1
                write dcn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
           * DC - Verilog-A
           .model nf sp_jfet1 type=1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                pre_osdi jfet1.osdi
                set filetype=binary
                dc vgs -4 1 1 vds -1 5 0.1
                write dcnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .model nf pjf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                set filetype=binary
                dc vgs 4 -1 -1 vds 1 -5 -0.1
                write dcp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
           * DC - Verilog-A
           .model nf sp_jfet1 type=-1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .control
                pre_osdi jfet1.osdi
                set filetype=binary
                dc vgs 4 -1 -1 vds 1 -5 -0.1
                write dcpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .model nf njf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 1 d 1.4k
            j1 d g s nf m=2 area=3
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
                setplot noise1
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .model nf sp_jfet1 type=1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 1 d 1.4k
            n1 d g s nf _mfactor=2 area=3 
            rs s 0 1k
            rg g 0 1meg
            c1 in g 1u
            cblk s 0 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi jfet1.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trannva.raw
                ac dec 50 0.1 1g
                write acnva.raw
                noise v(d) vin dec 50 1 1g 1
                setplot noise1
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .model pf pjf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 0 d 1.4k
            j1 d g s pf m=2 area=3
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
                setplot noise1
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .model pf sp_jfet1 type=-1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 0 d 1.4k
            n1 d g s pf _mfactor=2 area=3 
            rs s 1 1k
            rg g 1 1meg
            c1 in g 1u
            cblk s 1 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi jfet1.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranpva.raw
                ac dec 50 0.1 1g
                write acpva.raw
                noise v(d) vin dec 50 1 1g 1
                setplot noise1
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testninv.cir": """
            * Inverter
            .model nf njf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 1 d 2k
            j1 d g 0 nf m=2 area=3
            vin in 0 pulse -5 0 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-5 itl4=50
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
            .model nf sp_jfet1 type=1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 1 d 2k
            n1 d g 0 nf _mfactor=2 area=3
            vin in 0 pulse -5 0 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-5 itl4=50
            .control
                pre_osdi jfet1.osdi
                set filetype=binary
                tran 0.1n 5u 0 0.1n uic
                write traninvnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinv.cir": """
            * Inverter
            .model pf pjf vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 0 d 2k
            j1 d g 1 pf m=2 area=3
            vin in 0 pulse 10 15 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-5 itl4=50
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
            .model pf sp_jfet1 type=-1 vt0=-4 beta=2m lambda=0.05 rs=0.1 rd=0.1 cgs=10p cgd=20p kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 0 d 2k
            n1 d g 1 pf _mfactor=2 area=3
            vin in 0 pulse 10 15 1n 0.1n 0.1n 0.5u 1u
            rin in g 100
            .options method=gear reltol=1e-5 itl4=50
            .control
                pre_osdi jfet1.osdi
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
                ("onoise_j1", "onoise_n1", 1e-60), 
                ("onoise_j1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_j1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_j1_id", "onoise_n1_id", 1e-60), 
                ("onoise_j1_1overf", "onoise_n1_flicker", 1e-60), 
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
                ("onoise_j1", "onoise_n1", 1e-60), 
                ("onoise_j1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_j1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_j1_id", "onoise_n1_id", 1e-60), 
                ("onoise_j1_1overf", "onoise_n1_flicker", 1e-60), 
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
    # Temp function 
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])

    # PSinstanceinit()
    psiinit = astlib.func_def(dstl.data["ast"]["psmodel"], "PSinstanceinit")

    # Inline PSinstanceinit() call
    transform.inline_function(psiinit, tfunc, 0)

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])

    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))

    # Get PSids()
    psids = astlib.func_def(dstl.data["ast"]["psmodel"], "PSids")

    # print(compiler.dump_c(psids))
    # 1/0

    # See https://ngspice.sourceforge.io/literature.html
    #     Parker-Skellern JFET model
    #
    # Parker, A. E. and Skellern, D. J., “A Realistic Large-signal MESFET Model for SPICE,” IEEE Trans. on
    # Microwave Theory and Techniques, vol. MTT-45, no. 9, Sep. 1997, pp. 1563-1571
    # 
    # Need to solve 
    #   taug ddt(vgs_avg) + vgs_avg - vgsin = 0
    #   taug ddt(vgd_avg) + vgd_avg - vgdin = 0
    # 
    # vgsin and vgdin account for polarity of vds. 
    # For negative vds they are swapped vgs an dvgd. 
    #
    # Thermal model, need to solve
    #   taud ddt(p_avg) + p_avg - cd*vds = 0
    #
    # cd accounts for polarity of vds. 
    # For negative vds its sign is swapped. 
    #
    # vgs_avg .. vgstrap in PSids()
    # vgd_avg .. vgdtrap in PSids()
    #
    # if taug==0
    #   collapse vgs_avg, vgd_avg to ground
    #   vgs_trap = vgs
    #   vgd_trap = vgd
    # else
    #   vgs_trap = vgs_avg
    #   vgd_trap = vgd_avg
    #
    # if taud==0
    #   collapse p_avg to ground
    #   pAverage = vdst*idrain
    # else
    #   pAverage = p_avg
    #
    # Eliminate gds and gm computation, use Verilog-A ddx()
    
    # Inline PSids call
    transform.inline_function(psids, lfunc, 0, "psids_retval")
    
    # Inline PScharge call
    pscharge = astlib.func_def(dstl.data["ast"]["psmodel"], "PScharge")
    transform.inline_function(pscharge, lfunc, 0)

    # Get qgg() function
    devqmeyer = astlib.func_def(dstl.data["ast"]["psmodel"], "qgg")
    
    # Dereference arguments in all calls to qgg()
    transform.dereference_call_arguments(lfunc, "qgg", [10, 11])

    