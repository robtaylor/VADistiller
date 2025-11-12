# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# MOSFET level 3 configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

def config(**kwargs):
    return {
    # Input files
    "input_files": {
        # tag: file
        "devsup": "devsup.c", 
        "defs":   "vdmos/vdmosdefs.h", 
        "dev":    "vdmos/vdmos.c",  
        "param":  "vdmos/vdmospar.c",  
        "mparam": "vdmos/vdmosmpar.c",  
        "ask":    "vdmos/vdmosask.c", 
        "mask":   "vdmos/vdmosmask.c", 
        "setup":  "vdmos/vdmosset.c",  
        "temp":   "vdmos/vdmostemp.c",  
        "load":   "vdmos/vdmosload.c", 
        "noise":  "vdmos/vdmosnoi.c", 
    }, 
    # Tree patches applied to loaded files
    "tree_patches": {
        # Eliminate goto in the iterative solver loop
        "setup": [
            # No need to return, $fatal() interupts evaluation. 
            ("return(E_BADPARM);", ";"), 
            # Assume VDMOSvdsatGiven is false
            ("here->VDMOSvdsatGiven;", "0;"), 
            # Assume VDMOSvonGiven is false
            ("here->VDMOSvonGiven;", "0;"), 
        ],
        "temp": [
            # Get rid of goto in iterative solver
            (
                """
                for (iter = 0; iter < 25; iter++) {
                    xbv = tBreakdownVoltage - model->VDIObrkdEmissionCoeff*vt*log(cbv /
                        (here->VDIOtSatCur) + 1 - xbv / vt);
                    xcbv = here->VDIOtSatCur *
                        (exp((tBreakdownVoltage - xbv) / (model->VDIObrkdEmissionCoeff*vt)) - 1 + xbv / vt);
                    if (fabs(xcbv - cbv) <= tol) goto matched;
                }
                """,
                """
                for (iter = 0; iter < 25; iter = iter + 1) {
                    xbv = tBreakdownVoltage - model->VDIObrkdEmissionCoeff*vt*log(cbv /
                        (here->VDIOtSatCur) + 1 - xbv / vt);
                    xcbv = here->VDIOtSatCur *
                        (exp((tBreakdownVoltage - xbv) / (model->VDIObrkdEmissionCoeff*vt)) - 1 + xbv / vt);
                    if (fabs(xcbv - cbv) <= tol) iter = 25;
                }
                if (fabs(xcbv - cbv) <= tol) {
                    SPfrontEnd->IFerrorf(ERR_WARNING, "unable to match forward and reverse diode regions: bv = %g, ibv = %g", xbv, xcbv);
                }
                """
            )
        ], 
        "load": [
            # VDMOSqth is computed in the c ddt(v) way, despite this capacitor being linear
            (
                "*(ckt->CKTstate0 + here->VDMOSqth) = (delTemp-delTemp1)*capth + *(ckt->CKTstate1 + here->VDMOSqth);", 
                "*(ckt->CKTstate0 + here->VDMOSqth) = delTemp*capth;"
            ), 
            # Replace CKTstate1 with CKTstate0 (current and previous capacitance are added together)
            ("ckt->CKTstate1;", "ckt->CKTstate0;"), 
            # Insert code for capacitance scaling 
            # (the code for marking the reactive part does not work for VDMOS)
            (
                "here->VDMOScd = here->VDMOSmode * cdrain;", """
                here->VDMOScd = here->VDMOSmode * cdrain;
                capmodel_scale = max(cgdmin, cgdmax);
                if (capmodel_scale==0) {
                    capmodel_scale = 0;
                    capmodel_unscale = 1;
                } else {
                    capmodel_unscale = capmodel_scale;
                }
                """
            ), 
            # NIintegrate() must not be wrapped in if
            (
                """
                if (selfheat)
                {
                    error = NIintegrate(ckt, &gcTt, &ceqqth, capth, here->VDMOSqth);
                    if (error) return(error);
                    ceqqth = ceqqth - gcTt*delTemp + ckt->CKTag[0] *
                                *(ckt->CKTstate0 + here->VDMOSqth);
                }
                """, 
                """ 
                error = NIintegrate(ckt, &gcTt, &ceqqth, capth, here->VDMOSqth);
                if (error) return(error);
                ceqqth = ceqqth - gcTt*delTemp + ckt->CKTag[0] * *(ckt->CKTstate0 + here->VDMOSqth);
                """
            ), 
        ]
    }, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NMOS (1) or PMOS (-1). 

Output variables rs and rd were removed due to a conflict with model 
parameters. Their inverses are available as sourceconductance and 
drainconductance output variables. 

Output variables cbd, cbs, ig, id, is, and ib were renamed to c_bd, 
c_bs, i_g, i_d, i_s, i_b due to conflicts with model parameters. 
Parameter thermal renamed to thermal_enabled due to conflict with 
a Verilog-A discipline. 

Meyer charge is not computed and therefore not available. 
Output variables qgs, qgd, and qgb were removed. 

Parameters ic, icvds, icvgs, and icvbs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 

Noise model excludes Meyer capacitance currents from the drain 
current that is used for computing noise. This is a SPICE3 feature. 
Simplified noise model also excludes the capacitive current of the 
B-D diode. Due to the way OpenVAF handles c(v)*ddt(v) the implicit 
equations do not go away even if simplified noise model is used. 
""", 
    "va_file": "vdmos.va", 
    "va_module": "sp_vdmos", 
    # Verilog-A terminal names
    "terminals": [ 
        "d", 
        "g", 
        "s", 
        "t", 
        "tc", 
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "drain": "d_int", 
        "gate": "g_int", 
        "source": "s_int", 
        "body_diode": "bd_int", 
        "cktTemp": "t_int"
    }, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": { "VcktTemp": "tbr" }, 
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
        "mod": [ "model", "m", "defs", "VDMOSmodel" ], 
        "inst": [ "instance", "i", "defs", "VDMOSinstance" ], 
    },
    # Graft c namespace entries
    "graft_cname": {
        "mod": [
            # MOS3type was removed when we ignored nmos and pmos parameters
            ("int", "VDMOStype"),
            # This one is removed because it is a bitfield 
            ("int", "VDMOSqsGiven"), 
        ], 
        "inst": [
            ("double", "VDMOSdcCurrent"), 
            ("double", "capmodel_scale"), 
            ("double", "capmodel_unscale"), 
            ("int", "VDMOSthermalGiven"), 
        ], 
    }, 
    # Model and instance parameters table
    "model_params_table": "VDMOSmPTable", 
    "instance_params_table": "VDMOSpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            re.compile("^MOS3sen.*$"), 
        ], 
        "mpar": [
            re.compile("^nmos$"), 
            re.compile("^pmos$"), 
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
            # Output variables that might add implicit equations
            re.compile("^ig$"), re.compile("^id$"), 
            re.compile("^is$"), re.compile("^ib$"), 
            re.compile("^p$"), 
        ] if kwargs["outvars_intnodes"]==False else []), 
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
        # Output variables in conflict with model parameters
        "cgs": "c_gs", 
        "cgd": "c_gd", 
        "ig": "i_g", 
        "id": "i_d", 
        "is": "i_s", 
        "ib": "i_b", 
        "thermal": "thermal_enabled", 
    }, 
    "model_params_rename": {}, 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "NMOS (1) or PMOS (-1)", 
            "type": "int", 
            "outvar": False, 
            "default": "1",
            "member_name" : "VDMOStype", 
            "vascript": "VDMOStype = type;", 
        }, 
    },
    "graft_instance_params": {
        # Parameter thermal is a flag and is therefore ignored, add it manually
        "thermal_enabled": {
            "descr": "Thermal model switch on/off", 
            "type": "int", 
            "outvar": False, 
            "default": "0", 
            "member_name": "VDMOSthermal", 
            "given_flag_name": "VDMOSthermalGiven"
        }
    }, 
    # Function names
    "instance_param_write_func": "VDMOSparam",
    "model_param_write_func": "VDMOSmParam", 
    "instance_param_read_func": "VDMOSask", 
    "model_param_read_func": "VDMOSmAsk", 
    "setup_func": "VDMOSsetup", 
    "temp_func": "VDMOStemp", 
    "load_func": "VDMOSload", 
    "noise_func": "VDMOSnoise", 
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlim, 
        valimit.DEVfetlim, 
        valimit.DEVlimvds, 
        valimit.DEVlimitlog
    ], 
    # Do not tag reactive part of model
    "tag_react_model": False, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(g, s_int), V(d_int, s_int), V(b, s_int), and V(b, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
/* Previous vgs, vds */
[#state,VDMOSvgs#] = [#mod,VDMOStype#] * $limit(V(g_int, s_int), DEVlimitOldGet);
[#state,VDMOSvds#] = [#mod,VDMOStype#] * $limit(V(d_int, s_int), DEVlimitOldGet);
[#state,VDIOvoltage#] = [#mod,VDMOStype#] * $limit(V(bd_int, d_int), DEVlimitOldGet);
[#state,VDMOSdelTemp#] = $limit(V(t), DEVlimitOldGet);

/* vgdo value */
[#load,0,vgdo#] = [#state,VDMOSvgs#] - [#state,VDMOSvds#];

/* Von value */
[#load,0,von#] = [#inst,VDMOStVth#] * [#mod,VDMOStype#];
        """, 
        # Stores the new state of V(g, s_int), V(d_int, s_int), V(b, s_int), and V(b, d_int) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vgs#] = [#mod,VDMOStype#] * [#mod,VDMOSvth0#] + 0.1;
    [#load,0,vds#] = 0;
    [#load,0,vd#] = [#inst,VDIOtVcrit#];
    [#load,0,delTemp#] = 0;
end

[#load,0,vgs#] = [#mod,VDMOStype#] * $limit(V(g_int, s_int), DEVlimitNewSet, [#mod,VDMOStype#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vds#] = [#mod,VDMOStype#] * $limit(V(d_int, s_int), DEVlimitNewSet, [#mod,VDMOStype#] * [#load,0,vds#], [#load,0,limited#]);
[#load,0,vd#]  = [#mod,VDMOStype#] * $limit(V(bd_int, d_int), DEVlimitNewSet, [#mod,VDMOStype#] * [#load,0,vd#], [#load,0,limited#]);
[#load,0,delTemp#] = $limit(V(t), DEVlimitNewSet, [#load,0,delTemp#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_DIOLIM_BEFORE": """
/* Previous vd */
[#state,VDIOvoltage#] = [#mod,VDMOStype#] * $limit(V(bd_int, d), DEVlimitOldGet);
        """, 
        "PLACEHOLDER_DIOLIM_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vd#] = [#inst,VDIOtVcrit#];
end

[#load,0,vd#]  = [#mod,VDMOStype#] * $limit(V(bd_int, d), DEVlimitNewSet, [#mod,VDMOStype#] * [#load,0,vd#], [#load,0,limited#]);
        """
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "VDMOSsetup" ), 
        ( "temp",  "VDMOStemp" ), 
        ( "load",  "VDMOSload" ), 
        ( "noise", "VDMOSnoise" ), 
    ], 
    # Do not dump automatically generated residuals (contributions)
    "skip_residuals": True, 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {
        # Add contributions manually... the C source is a hard-to-sort-out mess
        ( "load", "VDMOSload" ): """
/* Internal MOSFET */
I(g_int) <+ [#mod,VDMOStype#] * ([#load,0,ceqgs#] + [#load,0,ceqgd#]);
I(d_int) <+ [#load,0,cdreq#] - [#mod,VDMOStype#] * [#load,0,ceqgd#]; 
I(s_int) <+ -[#load,0,cdreq#] - [#mod,VDMOStype#] * [#load,0,ceqgs#];

/* Body diode */
I(bd_int, s) <+ V(bd_int, s) * [#load,0,gspr#];
I(bd_int, d) <+ [#mod,VDMOStype#] * [#load,0,cdeq#];

/* Series resistors */
I(g_int, g) <+ V(g_int, g) * [#inst,VDMOSgateConductance#];
I(d_int, d) <+ V(d_int, d) * [#inst,VDMOSsourceConductance#];
I(s_int, s) <+ V(s_int, s) * [#inst,VDMOSdrainConductance#];

/* Thermal model */
V(tbr) <+ [#load,0,vCktTemp#];
I(t, tc) <+ V(t, tc) * [#load,0,gthjc#];
I(tc, t_int) <+ V(tc, t_int) * [#load,0,gthca#];
I(t) <+ -[#inst,VDMOScth#] + [#load,0,ceqqth#]; 
"""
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
        ("load", "capgs", 0): (("load", "vgs", 0), ("inst", "capmodel_scale"), ("inst", "capmodel_unscale"), True), 
        ("load", "capgd", 0): (("load", "vgd", 0), ("inst", "capmodel_scale"), ("inst", "capmodel_unscale"), True), 
    }, 
    # Jacobian terms to ignore (not removed from residuals)
    # List terms that make load processing puke. 
    # We will create residuals manually. 
    "exclude_jacobian_terms" : [
        ("load", "Vrd", 0), 
        ("load", "xnrm", 0), 
        ("load", "xrev", 0), 
    ], 
    # Jacobian terms that will be considered linear (added to residuals)
    "linear_jacobian_terms" : [
    ], 
    # Type can be either flicker or white. 
    "merge_noise": {}, 
    # Model structure variable for output variable setter translation
    "outvar_model_var": "model", 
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
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 0 5 0.02 vgs 0.4 1.6 0.2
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
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                dc vds 0 5 0.02 vgs 0.4 1.6 0.2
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
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 0 -5 -0.02 vgs -0.4 -1.6 -0.2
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
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi mos3.osdi
                set filetype=binary
                dc vds 0 -5 -0.02 vgs -0.4 -1.6 -0.2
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
                setplot previous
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
                setplot previous
                write noisenva.raw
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
                setplot previous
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
                setplot previous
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
            
            .options trtol=1.5 reltol=1.2e-7 chgtol=1e-18 itl4=100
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
    # Get DevCapVDMOS() function, transfrom it, and add it to the list of functions
    # that will be dumped in Verilog-A
    devcapvdmos = astlib.func_def(dstl.data["ast"]["devsup"], "DevCapVDMOS")
    dstl.add_funcdef(devcapvdmos)
    
    # Temp function
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])
    # Inline VDMOStempUpdate() function
    tupd = astlib.func_def(dstl.data["ast"]["temp"], "VDMOStempUpdate")
    transform.inline_function(tupd, tfunc, no_prefix=["model"], n=0)

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Inline VDMOStempUpdate() function
    tupd = astlib.func_def(dstl.data["ast"]["temp"], "VDMOStempUpdate")
    transform.inline_function(tupd, lfunc, no_prefix=["model"], n=0)
    
    # Dereference arguments ... in all calls to DEVqmeyer
    transform.dereference_call_arguments(lfunc, "DevCapVDMOS", [5, 6])

    # Replace ckt->CKTag[0]*_ with 0
    pat=compiler.ccex("ckt->CKTag[0]")
    for n1, p1, _ in astlib.Hierarchy(lfunc).matches(node=pat, wildcard="_"):
        p1.replace(c_ast.Constant("int", "0"))

    # Diode model is defined at the bottom along with the corresponding limiting
    # Put placeholders for before and after into the code
    # Find DEVpnjlim call
    n1, p1, h1 = astlib.Hierarchy(lfunc).first(
        lambda node: isinstance(node, c_ast.FuncCall) and
        isinstance(node.name, c_ast.ID) and 
        node.name.name == "DEVpnjlim"
    )
    # Move up to enclosing if
    for p2 in reversed(h1):
        n2 = p2.node()
        if isinstance(n2, c_ast.If):
            # Found enclosing if
            # Wrap if into before and after placeholders
            p2.replace(
                c_ast.Compound([
                    c_ast.ID("PLACEHOLDER_DIOLIM_BEFORE"), 
                    n2, 
                    c_ast.ID("PLACEHOLDER_DIOLIM_AFTER"), 
                ])
            )
            break
    
    # # Replace ckt->CKTgmin with ckt->CKTgmin/$mfactor
    # pat = compiler.ccex("ckt->CKTgmin")
    # for n, p, _ in astlib.Hierarchy(lfunc).matches(node=pat, wildcard="_"):
    #     p.replace(c_ast.BinaryOp("/", pat, c_ast.ID("$mfactor")))
    

    
