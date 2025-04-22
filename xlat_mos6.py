# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# MOSFET level 6 configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

common = importlib.import_module("xlat_cfg")

config = {
    # Input files
    "input_files": {
        # tag: file
        "devsup": "devsup.c", 
        "defs":   "mos6/mos6defs.h", 
        "dev":    "mos6/mos6.c",  
        "param":  "mos6/mos6par.c",  
        "mparam": "mos6/mos6mpar.c",  
        "ask":    "mos6/mos6ask.c", 
        "mask":   "mos6/mos6mask.c", 
        "setup":  "mos6/mos6set.c",  
        "temp":   "mos6/mos6temp.c",  
        "load":   "mos6/mos6load.c", 
    }, 
    # Tree patches applied to loaded files
    "tree_patches": {
        "ask": [
            # opvars access model parameters
            ("MOS6modPtr(here);", "model;"), 
        ], 
        "setup": [
            # Weird given flag that is always 0
            ("here->MOS6vdsatGiven;", "0;"), 
            ("here->MOS6vonGiven;", "0;"), 
            ("here->MOS6modeGiven;", "0;"), 
        ], 
        "temp": [
            # No need to do return after $fatal()
            ("return(E_BADPARM);", ";"), 
            ("return(E_PARMVAL);", ";"), 
            ("(1/(double)300);", "(1.0/300.0);"), 
        ], 
        "load": [
            # Replace CKTstate1 with CKTstate0 (current and previous capacitance are added together)
            ("ckt->CKTstate1;", "ckt->CKTstate0;"), 
            # We need it in noise analysis
			(
				"here->MOS3cd=here->MOS3mode * cdrain - here->MOS3cbd;", 
				"here->MOS3dcCurrent=here->MOS3mode * cdrain - here->MOS3cbd; here->MOS3cd=here->MOS3dcCurrent;"
			), 
        ], 
        "noise": [
        	# to get the resistive part of the current 
        	(
        		"inst->MOS3cd;", 
        		"inst->MOS3dcCurrent;"
        	), 
        ] if common.config["simplified_noise"]==True else []
    }, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NMOS (1) or PMOS (-1). 

Opvars rs and rd were removed due to a conflict with model parameters. 
Their inverses are available as sourceconductance and drainconductance 
opvars. 

Opvars cbd and cbs were renamed to c_bd and c_bs due to a conflict 
with model parameters. 

Meyer charge is not computed and therefore not available. Opvars qgs, 
qgd, and qgb were removed. 

Parameters ic, icvds, icvgs, and icvbs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 

Noise model excludes Meyer capacitance currents from the drain 
current that is used for computing noise. This is a SPICE3 feature. 
Simplified noise model also excludes the capacitive current of the 
B-D diode. Due to the way OpenVAF handles c(v)*ddt(v) the implicit 
equations do not go away even if simplified noise model is used. 
""", 
    "va_file": "mos6.va", 
    "va_module": "sp_mos6", 
    # Verilog-A terminal names
    "terminals": [ 
        "d", 
        "g", 
        "s", 
        "b"
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "internal#drain": "d_int", 
        "internal#source": "s_int"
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
        "mod": [ "model", "m", "defs", "MOS6model" ], 
        "inst": [ "instance", "i", "defs", "MOS6instance" ], 
    },
    # Graft c namespace entries
    "graft_cname": {
        "mod": [
            # MOS3type was removed when we ignored nmos and pmos parameters
            ("int", "MOS6type"), 
        ], 
        "inst": [
            ("double", "MOS6dcCurrent"), 
            ("double", "meyer_scale"), 
            ("double", "meyer_unscale"), 
        ], 
    }, 
    # Model and instance parameters table
    "model_params_table": "MOS6mPTable", 
    "instance_params_table": "MOS6pTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            re.compile("^MOS6sen.*$"), 
        ], 
        "mpar": [
            re.compile("^nmos$"), 
            re.compile("^pmos$"), 
            # Comment out if you want to have an opvar for series conductance
            # re.compile("^gd$"), 
            # re.compile("^gs$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^ic"), re.compile("^ic$"), # No initial condition
            re.compile("^.*node$"), # Nodes cannot be accessed
            re.compile("^.*nodeprime$"), # Nodes cannot be accessed
            # Conflicting with model params, useless, remove
            re.compile("^rs$"), 
            re.compile("^rd$"), 
            # Meyer charge is not computed 
            # SPICE numerically integrates Meyer capacitance, we do not
            re.compile("^qgs$"), 
            re.compile("^qgd$"), 
            re.compile("^qgb$"), 
        ]+([
            # Opvars that might add implicit equations
            re.compile("^ig$"), re.compile("^id$"), 
            re.compile("^is$"), re.compile("^ib$"), 
            re.compile("^p$"), 
        ] if common.config["opvars_intnodes"]==False else []), 
        "inst": [
        ], 
        "temp": [
        ], 
        "load": [
            # These are used in Meyer model, we don't need them
            re.compile("^vgs1$"), 
            re.compile("^vgd1$"), 
            re.compile("^vgb1$"), 
            # Bypass code is removed, we don't need these
            re.compile("^delvbs$"), 
            re.compile("^delvbd$"), 
            re.compile("^delvgs$"), 
            re.compile("^delvds$"), 
            re.compile("^delvgd$"), 
            re.compile("^cdhat$"), 
            re.compile("^cbhat$"), 
        ],
        "noise": [
        ]
    }, 
    # Parameter renaming
    "instance_params_rename": {
        # Opvars in conflict with model parameters
        "cbd": "c_bd", 
        "cbs": "c_bs", 
    }, 
    "model_params_rename": {
        "ps": "ps_mod", 
    }, 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "NMOS (1) or PMOS (-1)", 
            "type": "int", 
            "opvar": False, 
            "default": "1",
            "member_name" : "MOS6type", 
            "vascript": "MOS6type = type;", 
        }, 
    },
    "graft_instance_params": {}, 
    # Function names
    "instance_param_write_func": "MOS6param",
    "model_param_write_func": "MOS6mParam", 
    "instance_param_read_func": "MOS6ask", 
    "model_param_read_func": "MOS6mAsk", 
    "setup_func": "MOS6setup", 
    "temp_func": "MOS6temp", 
    "load_func": "MOS6load", 
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlim, 
        valimit.DEVfetlim, 
        valimit.DEVlimvds
    ], 
    # Do not tag reactive part of model
    "tag_react_model": True, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(g, s_int), V(d_int, s_int), V(b, s_int), and V(b, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
/* Previous vgs, vds, vbs, and vbd */
[#state,MOS6vgs#] = [#mod,MOS6type#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,MOS6vds#] = [#mod,MOS6type#] * $limit(V(d_int, s_int), DEVlimitOldGet);
[#state,MOS6vbs#] = [#mod,MOS6type#] * $limit(V(b, s_int), DEVlimitOldGet);
[#state,MOS6vbd#] = [#mod,MOS6type#] * $limit(V(b, d_int), DEVlimitOldGet);

/* Simplified von value used in limiting, does not require introduction of a hidden state */
[#load,0,von#] = [#mod,MOS6type#]*[#inst,MOS6tVbi#];
[#inst,MOS6von#] = [#mod,MOS6type#]*[#load,0,von#];
        """, 
        # Stores the new state of V(g, s_int), V(d_int, s_int), V(b, s_int), and V(b, d_int) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vbs#] = -1;
    [#load,0,vgs#] = [#mod,MOS6type#] * [#inst,MOS6tVto#];
    [#load,0,vds#] = 0;
    [#load,0,vbd#] = [#load,0,vbs#] - [#load,0,vds#];
end

[#load,0,vgs#] = [#mod,MOS6type#] * $limit(V(g, s_int), DEVlimitNewSet, [#mod,MOS6type#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vds#] = [#mod,MOS6type#] * $limit(V(d_int, s_int), DEVlimitNewSet, [#mod,MOS6type#] * [#load,0,vds#], [#load,0,limited#]);
[#load,0,vbs#] = [#mod,MOS6type#] * $limit(V(b, s_int), DEVlimitNewSet, [#mod,MOS6type#] * [#load,0,vbs#], [#load,0,limited#]);
[#load,0,vbd#] = [#mod,MOS6type#] * $limit(V(b, d_int), DEVlimitNewSet, [#mod,MOS6type#] * [#load,0,vbd#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_REACT_BEFORE": """
if ([#load,0,OxideCap#]==0) begin
    [#inst,meyer_scale#] = 0;
    [#inst,meyer_unscale#] = 1;
end else begin
    [#inst,meyer_scale#] = [#load,0,OxideCap#];
    [#inst,meyer_unscale#] = [#load,0,OxideCap#];
end
        """, 
        "PLACEHOLDER_REACT_AFTER": "", 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "MOS6setup" ), 
        ( "temp", "MOS6temp" ), 
        ( "load", "MOS6load" ), 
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
        ("load", "capgs", 0): (("load", "vgs", 0), ("inst", "meyer_scale"), ("inst", "meyer_unscale")), 
        ("load", "capgd", 0): (("load", "vgd", 0), ("inst", "meyer_scale"), ("inst", "meyer_unscale")), 
        ("load", "capgb", 0): (("load", "vgb", 0), ("inst", "meyer_scale"), ("inst", "meyer_unscale")), 
    }, 
    # Jacobian terms to ignore (not removed from residuals)
    "exclude_jacobian_terms" : [
        ("load", "xnrm", 0), 
        ("load", "xrev", 0), 
    ], 
    # Jacobian terms that will be considered linear (added to residuals)
    "linear_jacobian_terms" : [
        ("inst", "MOS6drainConductance"), 
        ("inst", "MOS6sourceConductance"), 
        ("inst", "MOS6gbs"), 
        ("inst", "MOS6gbd"), 
    ], 
    # Type can be either flicker or white. 
    "merge_noise": {}, 
    # Model structure variable for opvar setter translation
    "opvar_model_var": "model", 
}

validation = {
    "files": {
        "testn.cir": """
            * DC
            .model nm nmos level=3 
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            m1 d g 0 0 nm w=200u l=50u m=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-6
            .control
                set filetype=binary
                dc vgs 0.4 1.6 0.2 vds 0 5 0.02
                * dc vgs 1.5 1.6 0.2 vds 4.99 5 0.02
                write dcn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .model nm sp_mos3 type=1 
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            n1 d g 0 0 nm w=200u l=50u _mfactor=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-6
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                dc vgs 0.4 1.6 0.2 vds 0 5 0.02
                * dc vgs 1.5 1.6 0.2 vds 4.99 5 0.02
                write dcnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .model pm pmos level=3 
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            m1 d g 0 0 pm w=200u l=50u m=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-6
            .control
                set filetype=binary
                dc vgs -0.4 -1.6 -0.2 vds 0 -5 -0.02
                write dcp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .model pm sp_mos3 type=-1 
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            n1 d g 0 0 pm w=200u l=50u _mfactor=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0
            .options reltol=1e-6
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                dc vgs -0.4 -1.6 -0.2 vds 0 -5 -0.02
                write dcpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .model nm nmos level=3
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            vdd 1 0 10
            vd 1 10 0
            rd 10 d 25k
            m1 d g 0 0 nm w=200u l=50u m=2 nrs=1 nrd=1
            r1 1 g 81k
            r2 g 0 19k
            c1 in g 1u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trann.raw
                ac dec 50 0.1 10g
                write acn.raw
                noise v(d) vin dec 50 1 10g 1
                setplot noise1
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp
            .model nm sp_mos3 type=1
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            vdd 1 0 10
            vd 1 10 0
            rd 10 d 25k
            n1 d g 0 0 nm w=200u l=50u m=2 nrs=1 nrd=1
            r1 1 g 81k
            r2 g 0 19k
            c1 in g 1u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write trannva.raw
                ac dec 50 0.1 10g
                write acnva.raw
                noise v(d) vin dec 50 1 10g 1
                setplot noise1
                write noisenva.raw
                set filetype=ascii 
                write dbg.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .model pm pmos level=3
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            vdd 1 0 10
            vd 10 0 0
            rd 10 d 25k
            m1 d g 1 1 pm w=200u l=50u m=2 nrs=1 nrd=1
            r1 1 g 19k
            r2 g 0 81k
            c1 in g 1u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranp.raw
                ac dec 50 0.1 10g
                write acp.raw
                noise v(d) vin dec 50 1 10g 1
                setplot noise1
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .model pm sp_mos3 type=-1
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1
            vdd 1 0 10
            vd 10 0 0
            rd 10 d 25k
            n1 d g 1 1 pm w=200u l=50u m=2 nrs=1 nrd=1
            r1 1 g 19k
            r2 g 0 81k
            c1 in g 1u
            vin in 0 dc 0 ac 1 sin 0 10m 1k 
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                tran 0.01m 200m 1m uic
                write tranpva.raw
                ac dec 50 0.1 10g
                write acpva.raw
                noise v(d) vin dec 50 1 10g 1
                setplot noise1
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testinv.cir": """
            * CMOS inverter
            .model nm nmos level=3
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1

            .model pm pmos level=3
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1

            vdd 10 0 5
            rsup 10 1 0.1
            m1 out in 0 0 nm w=200u l=50u m=2 nrs=1 nrd=1
            m2 out in 1 1 pm w=200u l=50u m=2 nrs=1 nrd=1
            r1 out 0 r=100k
            vin in 0 0 pulse 0 5 1u 100n 100n 1u 2u
            
            * Need very tight tolerances because LTE and numerical integration 
            * are different in builting SPICE3 models with Meyer capacitances. 
            .options trtol=1.5 reltol=1.2e-7 chgtol=1e-18 itl4=100
            .control
                set filetype=binary
                tran 5p 2u 0 5n uic
                write traninv.raw
                *rusage all
            .endc
            .end
        """, 
        "testinvva.cir": """
            * CMOS inverter - Verilog-A
            .model nm sp_mos3 type=1
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1

            .model pm sp_mos3 type=-1
            + phi=0.600000 tox=2.1200e-08
            + xj=0.200000u tpg=1 vto=-1 delta=6.9670e-01
            + ld=1.6470e-07 kp=9.6379e-05 uo=591.7 theta=8.1220e-02
            + rsh=8.5450e+01 gamma=0.5863 nsub=1.6160e+16
            + nfs=5.0000e+12 vmax=2.0820e+05 eta=7.0660e-02
            + kappa=1.3960e-01 cgdo=4.0241e-10 cgso=4.0241e-10
            + cgbo=3.6144e-10 cj=3.8541e-04 mj=1.1854
            + cjsw=1.3940e-10 mjsw=0.125195 pb=0.800000
            + kf=0.032f af=1

            vdd 10 0 5
            rsup 10 1 0.1
            n1 out in 0 0 nm w=200u l=50u m=2 nrs=1 nrd=1
            n2 out in 1 1 pm w=200u l=50u m=2 nrs=1 nrd=1
            r1 out 0 r=100k
            vin in 0 0 pulse 0 5 1u 100n 100n 1u 2u
            
            .options trtol=1.5 reltol=1.2e-7 chgtol=¸1e-18 itl4=100
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                tran 5p 2u 0 5n uic
                write traninvva.raw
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
        ["$(NGSPICE)", "-b", "testinv.cir"], 
        ["$(NGSPICE)", "-b", "testinvva.cir"], 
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
            ]
        }, 
        {	
            "file1": ("dcp.raw", 0), 
            "file2": ("dcpva.raw", 0), 
            "vectors": [ 
                ("i(vds)", "i(vds)", 1e-12), 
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
                ("onoise_m1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_m1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_m1_id", "onoise_n1_id", 1e-60), 
                ("onoise_m1_1overf", "onoise_n1_flicker", 1e-60), 
                ("onoise_m1", "onoise_n1", 1e-60), 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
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
                ("onoise_m1", "onoise_n1", 1e-60), 
                ("onoise_m1_rd", "onoise_n1_rd", 1e-60), 
                ("onoise_m1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_m1_id", "onoise_n1_id", 1e-60), 
                ("onoise_m1_1overf", "onoise_n1_flicker", 1e-60), 
            ]
        },
        {	
            # Mostly good match, but some spikes are outside default vntol=1e-6, abstol=1e-12. 
            # Uses global reference for reltol. 
            "file1": ("traninv.raw", 0, "time"), 
            "file2": ("traninvva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(out)", "v(out)", 1e-6, {"tolref": "global", "dtw": False}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global", "dtw": False}), 
            ]
        },
    ]
}

def customize(dstl, config):
    # Get DEVqmeyer() function, transfrom it, and add it to the list of functions
    # that will be dumped in Verilog-A
    devqmeyer = astlib.func_def(dstl.data["ast"]["devsup"], "DEVqmeyer")
    dstl.add_funcdef(devqmeyer, opaque_args={"vdsat": "_vdsat"})

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])

    # Remove declaration of SenCond
    #transform.eliminate_declarations(lfunc, "SenCond")
    # Remove assignments to SenCond
    #transform.eliminate_assignments(lfunc, "SenCond")
    # Dereference arguments ... in all calls to DEVqmeyer
    transform.dereference_call_arguments(lfunc, "DEVqmeyer", [5, 6, 7])

    # Replace ckt->CKTgmin with ckt->CKTgmin/$mfactor
    pat = compiler.ccex("ckt->CKTgmin")
    for n, p, _ in astlib.Hierarchy(lfunc).matches(node=pat, wildcard="_"):
        p.replace(c_ast.BinaryOp("/", pat, c_ast.ID("$mfactor")))

def customize_post(dstl, config):
    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    transform.scalarize_indexed_arrays(lfunc)
    dstl.scalarize_indexed_array_assignments(lfunc)
    

    
