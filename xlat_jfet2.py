# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# JFET level 2 configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

def config(**kwargs):
    return {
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
			# Store DC current separately before capacitive current is added to it
			# We need it in noise analysis
			(
				"cd=cd-*(ckt->CKTstate0 + here->JFET2cqgd);", 
				"here->JFET2dcCurrent=cd; cd=cd-*(ckt->CKTstate0 + here->JFET2cqgd);"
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
        "noise": [
			# Use JFETdcCurrent grafted field instead of DIOcurrent state 
			# to get the resistive part of the current 
			(
				"*(ckt->CKTstate0 + inst->JFET2cd);", 
				"inst->JFET2dcCurrent;"
			), 
		] if kwargs["simplified_noise"]==True else [], 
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
            idrain_unscaled = idrain;
            if (TAUD==0) {
                pAverage = vdst*idrain_unscaled;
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
            # Get rid of charge computation, simplify calacitance computation
            (
"""
            double vgs1  = VGS1;
            double vgd1  = VGD1;
            double qgga=QGG(vgs ,vgd ,&cgsna,&cgdna);
            double qggb=QGG(vgs1,vgd ,&a_cap,&cgdnb);
            double qggc=QGG(vgs ,vgd1,&cgsnc,&a_cap);
            double qggd=QGG(vgs1,vgd1,&a_cap,&a_cap);
            QGS_NOW = QGS_BEFORE + 0.5 * (qgga-qggb + qggc-qggd);
            QGD_NOW = QGD_BEFORE + 0.5 * (qgga-qggc + qggb-qggd);
            *capgs = 0.5 * (cgsna + cgsnc);
            *capgd = 0.5 * (cgdna + cgdnb);
""", 
"""
            QGG(vgs, vgd, cgsna, cgdna);
            *capgs = cgsna;
            *capgd = cgdna;
"""
            )
        ], 
	}, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NJF (1) or PJF (-1). 

Output variables id, is, ig, and igd were renamed to i_d, i_s, i_g, 
and i_gd due to a conflict between is and model parameter is. To keep 
names consistent all current output variables were renamed. 

Output variable p was renamed to pwr due to a conflict with a model 
parameter. Output variables vtrap and vpave were removed. 

Parameters ic, ic-vds, and ic-vgs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 

Averaging of vgs, vgd, and power dissipation is implemented via 
internal nodes vgs_avg, vgd_avg, and p_avg. Setting model parameter 
taug to 0 collapses vgs_avg and vgd_avg to ground. Setting model 
parameter taud collapses p_avg to ground. 

When computing output variables gm and gds the effects of average 
vgs, vgs, and power are not taken into account. 

G-D and G-S charge is not computed. Output variables qgs and qgd 
were removed. 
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
        "vgd_avg": "vgd_avg", 
        "p_avg": "p_avg", 
    }, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": {}, 
    # Grafted internal nodes, a set with entries of the form
    # (Verilog-A node name, node field name)
    "graft_internals": {
        # Internal node for averaging vgs, vds, and power
        ("vgs_avg", None), 
        ("vgd_avg", None), 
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
			# JFET2type was removed when we ignored njf and pjf parameters
			("int", "JFET2type"), 
		], 
    	"inst": [
			("double", "JFET2dcCurrent"), 
		], 
        "load": [
            # Need this for unifying the two calls to PSids()
            ("double", ("vgsin", 0)), 
            ("double", ("vgdin", 0)), 
            # Idrain before scaling
            ("double", ("idrain_unscaled", 0)), 
            # ddt(v) normalization
            ("double", ("vcnorm", 0)), 
            ("double", ("psids_retval", 0)), 
        ]
    }, 
    # Model and instance parameters table
    "model_params_table": "JFET2mPTable", 
    "instance_params_table": "JFET2pTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            # States used for averaging
            re.compile("^JFET2vtrap$"), 
            re.compile("^JFET2vgstrap$"), 
            re.compile("^JFET2pave$"), 
        ], 
        "mpar": [
            re.compile("^njf$"), 
            re.compile("^pjf$"), 
            # Comment out if you want to have an output variable for series conductance
            # re.compile("^gd$"), 
            # re.compile("^gs$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^ic-"), re.compile("^ic$"), # No initial condition
            re.compile("^.*-node$"), # Nodes cannot be accessed
            re.compile("^qgs$"), 
            re.compile("^qgd$"), 
            # Average values are not accessible as output variables
            re.compile("^vtrap$"), 
            re.compile("^vpave$"), 
        ]+([
            # Output variables that might add implicit equations
            re.compile("^i_g$"), re.compile("^i_d$"), 
            re.compile("^i_s$"), re.compile("^i_gd$"), 
            re.compile("^pwr$"), 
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
        "id": "i_d",
        "is": "i_s",
        "ig": "i_g",
        "igd": "i_gd",
        "p": "pwr", 
    }, 
    "model_params_rename": {}, 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "N-type (1) or P-type (-1)", 
            "type": "int", 
            "outvar": False, 
            "default": "1",
            "member_name" : "JFET2type", 
            "vascript": "JFET2type = type;", 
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
    "tag_react_model": True, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(g, s_int) and V(g, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,JFET2vgs#] = [#mod,JFET2type#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,JFET2vgd#] = [#mod,JFET2type#] * $limit(V(g, d_int), DEVlimitOldGet);
        """, 
        # Stores the new state of V(g, s_int) and V(g, d_int) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vgs#] = -1;
    [#load,0,vgd#] = -1;
end
[#load,0,vgs#] = [#mod,JFET2type#] * $limit(V(g, s_int), DEVlimitNewSet, [#mod,JFET2type#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vgd#] = [#mod,JFET2type#] * $limit(V(g, d_int), DEVlimitNewSet, [#mod,JFET2type#] * [#load,0,vgd#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_REACT_BEFORE": """
[#load,0,vcnorm#] = cgs;
if ([#load,0,vcnorm#]<=0) begin
    [#load,0,vcnorm#] = cgd;
end
if ([#load,0,vcnorm#]<=0) begin
    [#load,0,vcnorm#] = 1;
end
        """, 
        "PLACEHOLDER_REACT_AFTER": "", 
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
        # Ground vgs_avg and vgd_avg if taug is 0
        # Ground p_avg if taud is 0
        ( "setup", "JFET2setup" ): """
if (taug==0) begin
  V(vgs_avg) <+ 0;
  V(vgd_avg) <+ 0;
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
I(vgs_avg) <+ V(vgs_avg) + [#mpar,taug#] * ddt(V(vgs_avg)) - [#load,0,vgsin#];
I(vgd_avg) <+ V(vgd_avg) + [#mpar,taug#] * ddt(V(vgd_avg)) - [#load,0,vgdin#];
// Use idrain_unscaled (before idrain is scaled with average power)
I(p_avg) <+ V(p_avg) + [#mpar,taud#] * ddt(V(p_avg)) - [#load,0,vdst#]*[#load,0,idrain_unscaled#];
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
    # Assignments to these variables should not be processed for nonlinear Jacobian term removal
    "exclude_assignments" : [
        # This is the DC current computed by PSids(), it should be left untouched
        ("load", "idrain", 0)
    ], 
    # Noise source merging (name, type)
    # Type can be either flicker or white. 
    "merge_noise": {},
}

validation = {
    "files": {
        "testn.cir": """
            * DC
            .model nf njf level=2 acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 
            + fc=0.3 hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=-1
            vds d 0 dc=1
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds -0.2 5 0.1 vgs -1.75 0 0.25
                * dc vds 1 5 0.1e2
                write dcn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .model nf sp_jfet2 type=1 acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 
            + fc=0.3 hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=-1
            vds d 0 dc=1
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                dc vds -0.2 5 0.1 vgs -1.75 0 0.25
                * dc vds 1 5 0.1e2
                write dcnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .model nf pjf level=2 acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 
            + fc=0.3 hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34
            j1 d g 0 nf m=2 area=3
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 0.2 -5 -0.1 vgs 1.75 0 -0.25
                write dcp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .model nf sp_jfet2 type=-1 acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 
            + fc=0.3 hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34
            n1 d g 0 nf _mfactor=2 area=3 
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                dc vds 0.2 -5 -0.1 vgs 1.75 0 -0.25
                write dcpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .model nf njf level=2
            + acgam=0.11 beta=0.3 
            + cgd=200f cgs=820f 
            + delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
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
                ac dec 50 0.1 100g
                write acn.raw
                noise v(d) vin dec 50 1 100g 1
                setplot previous
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .model nf sp_jfet2 type=1 
            + acgam=0.11 beta=0.3 
            + cgd=200f cgs=820f 
            + delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 1 d 1.4k
            n1 d g s nf _mfactor=2 area=3
            rs s 0 1k
            rg g 0 1meg
            c1 in g 1u
            cblk s 0 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trannva.raw
                ac dec 50 0.1 100g
                write acnva.raw
                noise v(d) vin dec 50 1 100g 1
                setplot previous
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .model pf pjf level=2 
            + acgam=0.11 beta=0.3 
            + cgd=200f cgs=820f 
            + delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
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
                ac dec 50 0.1 100g
                write acp.raw
                noise v(d) vin dec 50 1 100g 1
                setplot previous
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .model pf sp_jfet2 type=-1 
            + acgam=0.11 beta=0.3 
            + cgd=200f cgs=820f 
            + delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 
            + taud=10u taug=1m 
            + vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 10
            rd 0 d 1.4k
            n1 d g s pf _mfactor=2 area=3 
            rs s 1 1k
            rg g 1 1meg
            c1 in g 1u
            cblk s 1 100u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranpva.raw
                ac dec 50 0.1 100g
                write acpva.raw
                noise v(d) vin dec 50 1 100g 1
                setplot previous
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testninv.cir": """
            * Inverter
            .model nf njf level=2 
            + acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 taud=10u taug=1m vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 3
            rd 1 d 0.2k
            j1 d g 0 nf m=2 area=3
            vin in 0 pulse -2 0 100p 10p 10p 5n 10n
            rin in g 100
            .options method=gear reltol=1e-6 itl4=50
            .control
                set filetype=binary
                tran 10p 20n 0 10p uic
                write traninvn.raw
                *rusage all
            .endc
            .end
        """, 
        "testninvva.cir": """
            * Inverter - Verilog-A
            .model nf sp_jfet2 type=1 
            + acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 taud=10u taug=1m vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 3
            rd 1 d 0.2k
            n1 d g 0 nf _mfactor=2 area=3
            vin in 0 pulse -2 0 100p 10p 10p 5n 10n
            rin in g 100
            .options method=gear reltol=1e-6 itl4=50
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                tran 10p 20n 0 10p uic
                write traninvnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinv.cir": """
            * Inverter
            .model pf pjf level=2
            + acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 taud=10u taug=1m vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 3
            rd 0 d 0.2k
            j1 d g 1 pf m=2 area=3
            vin in 0 pulse 5 3 100p 10p 10p 5n 10n
            rin in g 100
            .options method=gear reltol=1e-6 itl4=50
            .control
                set filetype=binary
                tran 10p 20n 0 10p uic
                write traninvp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinvva.cir": """
            * Inverter - Verilog-A
            .model pf sp_jfet2 type=-1 
            + acgam=0.11 beta=0.3 cgd=200f cgs=820f delta=0.1 fc=0.3 
            + hfeta=0.1 hfe1=0.05 hfe2=0.17 hfgam=0.09 hfg1=0.06 hfg2=0.01
            + ibd=800p is=1.1p lfgam=0.03 lfg1=0.008 lfg2=0.0 mvst=0.04
            + n=1.15 p=2.4 q=2.0 rs=0.7 rd=1 taud=10u taug=1m vbd=1.2 vbi=0.8
            + vst=0.07 vto=-1.5 xc=0.2 xi=0.18 z=0.34 kf=1e-14 af=1
            vdd 1 0 dc 3
            rd 0 d 0.2k
            n1 d g 1 pf _mfactor=2 area=3
            vin in 0 pulse 5 3 100p 10p 10p 5n 10n
            rin in g 100
            .options method=gear reltol=1e-6 itl4=50
            .control
                pre_osdi jfet2.osdi
                set filetype=binary
                tran 10p 20n 0 10p uic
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

    # Temp function 
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])

    # PSinstanceinit()
    psiinit = astlib.func_def(dstl.data["ast"]["psmodel"], "PSinstanceinit")

    # Inline PSinstanceinit() call
    transform.inline_function(psiinit, tfunc, n=0)

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])

    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))

    # Get PSids()
    psids = astlib.func_def(dstl.data["ast"]["psmodel"], "PSids")

    # Remove dereferencing from variables in PSids()
    for name in [ "igs", "igd", "ggs", "ggd", "Gm", "Gds" ]:
        transform.remove_dereference_from_variable(psids, name)

    # Remove addres of from arguments in all calls to PSids()
    transform.remove_addressof_from_call_arguments(lfunc, "PSids", [5, 6, 7, 8, 9, 10])

    # Inline PSids call
    transform.inline_function(psids, lfunc, n=0, retval_name="psids_retval")
    
    # Get PScharge() definition
    pscharge = astlib.func_def(dstl.data["ast"]["psmodel"], "PScharge")

    # Remove dereferencing from variables in PScharge()
    transform.remove_dereference_from_variable(pscharge, "capgs")
    transform.remove_dereference_from_variable(pscharge, "capgd")

    # Remove addres of from arguments in all calls to PScharge()
    transform.remove_addressof_from_call_arguments(lfunc, "PScharge", [5, 6])

    # Inline PScharge() call
    transform.inline_function(pscharge, lfunc, n=0)

    # Get qgg() function, transfrom it, and add it to the list of functions
    # that will be dumped in Verilog-A
    qgg = astlib.func_def(dstl.data["ast"]["psmodel"], "qgg")
    dstl.add_funcdef(qgg)

    # print(compiler.dump_c(lfunc))
    # 1/0
    
    
    
    
    