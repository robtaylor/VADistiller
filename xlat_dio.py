# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Diode configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

common = importlib.import_module("xlat_cfg")

config = {
    "input_files": {
        # tag: file
        "defs":   "dio/diodefs.h", 
        "dev":    "dio/dio.c",  
        "param":  "dio/dioparam.c",  
        "mparam": "dio/diompar.c",  
        "ask":    "dio/dioask.c", 
        "mask":   "dio/diomask.c", 
        "setup":  "dio/diosetup.c",  
        "temp":   "dio/diotemp.c",  
        "load":   "dio/dioload.c", 
    }, 
	"tree_patches": {
        "temp": [
            # Matching forward and reverse current, this loop will be unwrapped
            # Add a warning if matching fails. 
            ("""
                tol=ckt->CKTreltol*cbv;
                xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(1+cbv/(here->DIOtSatCur));
                for(iter=0 ; iter < 25 ; iter++) {
                    xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(cbv/
                            (here->DIOtSatCur)+1-xbv/vt);
                    xcbv=here->DIOtSatCur *
                            (exp((tBreakdownVoltage-xbv)/(model->DIObrkdEmissionCoeff*vt))-1+xbv/vt);
                    if (fabs(xcbv-cbv) <= tol) goto matched;
                }
            """, """
                tol=ckt->CKTreltol*cbv;
                xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*
                    log(1+cbv/(here->DIOtSatCur));
                for(iter=0 ; iter < 25 ; iter++) {
                    xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(cbv/
                            (here->DIOtSatCur)+1-xbv/vt);
                    xcbv=here->DIOtSatCur *
                            (exp((tBreakdownVoltage-xbv)/(model->DIObrkdEmissionCoeff*vt))-1+xbv/vt);
                    if (fabs(xcbv-cbv) <= tol) break;
                }
                if (!(fabs(xcbv-cbv) < tol)) {
                    SPfrontEnd->IFerrorf(ERR_WARNING, "unable to match forward and reverse diode regions: bv = %g, ibv = %g", xbv, xcbv);
                }
            """),
        ], 
        "load": [
            # Store DC current separately before capacitive current is added to it
            # We need it for simple noise analyses where we ignore the dq/dt part 
            # of the current (i.e. in small-signal noise analysis the current is 
            # computed by an operating point analysis thus ignoring dq/dt). 
            (
                "cd=cd+*(ckt->CKTstate0 + here->DIOcapCurrent);", 
                "here->DIOdcCurrent=cd; cd=cd+*(ckt->CKTstate0 + here->DIOcapCurrent);"
            ), 
            # Remove self-heating model input initialization
            (
                "*(ckt->CKTstate0+here->DIOqth) = model->DIOcth0 * delTemp;", 
                ";"
            ), 
        ], 
        "noise": [
            # Use DIOdcCurrent grafted field instead of DIOcurrent state 
            # to get the resistive part of the current 
            (
                "*(ckt->CKTstate0 + inst->DIOcurrent);", 
                "inst->DIOdcCurrent;"
            ), 
        ] if common.config["simplified_noise"]==True else []
    }, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Model parameters area, pj, lm, lp, wm, and wp were renamed to 
model_area, model_pj, model_lm, model_lp, model_wm, and model_wp 
due to name conflicts with instance parameters. 

Parameter ic was removed. Initial conditions should be set via the 
simulator's initial conditions mechanism. 

Instance parameter thermal and model parameters rth0 and cth0 were 
removed because the model does not support self-heating. 

Opvar alias c was removed due to a conflict with a terminal name.  
""", 
    "va_file": "diode.va", 
    "va_module": "sp_diode", 
    # Verilog-A terminal names
    "terminals": [ 
        "a", 
        "c", 
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "internal": "a_int"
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
        "mod": [ "model", "m", "defs", "DIOmodel" ], 
        "inst": [ "instance", "i", "defs", "DIOinstance" ], 
    },
	# Graft c namespace entries
    "graft_cname": {
        "inst": [
            ("double", "DIOdcCurrent"), 
        ]
    }, 
    # Model and instance parameters table
    "model_params_table": "DIOmPTable", 
    "instance_params_table": "DIOpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            re.compile("^DIOsen.*$"), 
            re.compile("^DIOqth$"), # no self-heating model 
            re.compile("^DIOcqth$"), # no self-heating model 
            re.compile("^DIOdeltemp$"), # no self-heating model 
            re.compile("^DIOdIdio_dT$"), # no self-heating model 
        ], 
        "mpar": [
            re.compile("^d$"), 
            re.compile("^rth0$"), # no self-heating model
            re.compile("^cth0$"), # no self-heating model
            # Comment out if you want to have an opvar for series conductance
            # re.compile("^cond$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^thermal$"), # no self-heating model
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^ic$"), # No initial condition
            re.compile("^c$"), # No aliases for opvars (alias for id)
        ]+([
            # Opvars that might add implicit equations
            re.compile("^id$"), 
            re.compile("^capcur$"), 
            re.compile("^p$"), 
        ] if common.config["opvars_intnodes"]==False else []), 
        "inst": [
            re.compile("^DIOthermal$"), 
            re.compile(".*_dT$"), 
            re.compile("^DIOdIth_dVrs$"), 
              re.compile("^DIOdIth_dVdio$"), 
        ], 
        "temp": [
            re.compile(".*_dT$"), 
        ], 
        "load": [
            re.compile(".*_dT$"), 
            re.compile("^Check_th$"), 
            re.compile("^deldelTemp$"), 
            re.compile("^cdhat$"), 
        ],
        "noise": [
            re.compile("^tempOnoise$"), 
            re.compile("^tempInoise$"), 
            re.compile("^i$"), 
            re.compile("^Check_th$"), 
            re.compile("^dIth_dVdio$"), 
            re.compile("^dIth_dVrs$"), 
        ]
    }, 
    # Parameter renaming
    "instance_params_rename": {}, 
    "model_params_rename": {
        "area": "model_area", 
        "pj": "model_pj", 
        "lm": "model_lm", 
        "lp": "model_lp", 
        "wm": "model_wm", 
        "wp": "model_wp", 
    }, 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance parameters (replaces a parameter that exists)
    "graft_model_params": {},
    "graft_instance_params": {}, 
    # Function names
    "instance_param_write_func": "DIOparam",
    "model_param_write_func": "DIOmParam", 
    "instance_param_read_func": "DIOask", 
    "model_param_read_func": "DIOmAsk", 
    "setup_func": "DIOsetup",
    "temp_func": "DIOtemp",
    "load_func": "DIOload",
    "noise_func": "DIOnoise",
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlimNgspice
    ], 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(a_int,c) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,DIOvoltage#] = $limit(V(a_int,c), DEVlimitOldGet);
        """, 
        # Stores the new state of v(a_int,c) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vd#] = [#inst,DIOtVcrit#];
end
[#load,0,vd#] = $limit(V(a_int,c), DEVlimitNewSet, [#load,0,vd#], [#load,0,limited#]);
        """, 
        # Keep the gmin value added to gd and cd
        "PLACEHOLDER_REACT_BEFORE": "", 
        # Remove gmin from gd and cd, add gmin/$mfactor so that the model
        # behaves like the original Ngspice model. 
        "PLACEHOLDER_REACT_AFTER": """
[#load,0,gd#] = [#load,0,gd#] - [#lconst,gmin#] + [#lconst,gmin#] / $mfactor;
[#load,0,cd#] = [#load,0,cd#] - [#lconst,gmin#] * [#load,0,vd#] + [#lconst,gmin#] / $mfactor * [#load,0,vd#];
        """, 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "DIOsetup" ), 
        ( "temp", "DIOtemp" ), 
        ( "load", "DIOload" ), 
        ( "noise", "DIOnoise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {}, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {
        ("CKTgmin", "lconst"), 
    }, 
}

# If there are multiple analyses in a single Ngspice netlist
# the diode scaling code is correct only for the first analysis. 
# Performing reset and to reparse the circuit avoids this bug 
# so that subsequent analyses are also correct. 

# For large area, m pairs there is a discrepancy in reverse current before breakdown
validation = {
    "files": {
        "test.cir": """
            * DC
            .model dmod d is=1e-12 n=2 rs=0.1 cjo=100p vj=1 m=0.5 tt=1u bv=50 
            v1 1 0 dc=0
            d1 1 0 dmod m=2 area=3
            * .options reltol=1e-6
            .control
                set filetype=binary
                dc v1 -55 2 0.5
                write dc.raw
                rusage all
                *op
                *print i(v1)
            .endc
            .end
        """, 
        "testva.cir": """
           * DC - Verilog-A
           .model dmod sp_diode is=1e-12 n=2 rs=0.1 cjo=100p vj=1 m=0.5 tt=1u bv=50 
            v1 1 0 dc=0
            n1 1 0 dmod _mfactor=2 area=3
            * .options reltol=1e-6
            .control
                pre_osdi diode.osdi
                set filetype=binary
                dc v1 -55 2 0.5
                write dcva.raw
                rusage all
                *op
                *print i(v1)
            .endc
            .end
        """, 
        "testac.cir": """
            * AC
            .model dmod d is=1e-12 n=2 rs=0.1 bv=50 cjo=100p vj=1 m=0.5 tt=1u af=1e-14 kf=2
            v1 1 0 dc=1.0 ac=1
            r1 1 2 r=10
            d1 2 0 dmod m=3 area=5

            v2 10 0 dc=-1.0 ac=1
            r2 10 20 r=10
            d2 20 0 dmod m=3 area=5
            .control
                set filetype=binary
                ac dec 10 1 1g
                write ac.raw

                reset
                noise v(2) v1 dec 10 0.1 1g 1
                setplot noise1
                write noise1.raw

                reset
                destroy all
                noise v(20) v2 dec 10 0.1 1g 1
                setplot noise1
                write noise2.raw
            .endc
            .end
        """, 
        "testacva.cir": """
            * AC - Verilog-A
            .model dmod sp_diode is=1e-12 n=2 rs=0.1 bv=50 cjo=100p vj=1 m=0.5 tt=1u af=1e-14 kf=2
            v1 1 0 dc=1.0 ac=1
            r1 1 2 r=10
            n1 2 0 dmod _mfactor=3 area=5

            v2 10 0 dc=-1.0 ac=1
            r2 10 20 r=10
            n2 20 0 dmod _mfactor=3 area=5
            .control
                pre_osdi diode.osdi
                set filetype=binary
                ac dec 10 1 1g
                write acva.raw

                reset
                noise v(2) v1 dec 10 0.1 1g 1
                setplot noise1
                write noise1va.raw

                reset
                destroy all
                noise v(20) v2 dec 10 0.1 1g 1
                setplot noise1
                write noise2va.raw
            .endc
            .end
        """, 
        # When not in UIC mode OSDI transient initialization differs from
        # initialization of Ngspice builtins. 
        # Therefore validation is performed with UIC transient. 
        "testrr.cir": """
            * Reverse recovery
            .model dmod d is=1e-12 n=2 rs=0.1 bv=50 cjo=100p vj=1 m=0.5 tt=1u 
            * af=1e-14 kf=2
            v1 1 0 dc=0 pulse 10 -10 1u 1n 
            r1 1 2 r=10
            d1 2 0 dmod m=3 area=5
            .options method=gear
            .control
                set filetype=binary
                tran 1n 1.1u uic
                write rr.raw
            .endc
            .end
        """, 
        "testrrva.cir": """
            * Reverse recovery
            .model dmod sp_diode is=1e-12 n=2 rs=0.1 bv=50 cjo=100p vj=1 m=0.5 tt=1u
            v1 1 0 dc=0 pulse 10 -10 1u 1n 
            r1 1 2 r=10
            n1 2 0 dmod _mfactor=3 area=5
            .options method=gear
            .control
                pre_osdi diode.osdi
                set filetype=binary
                tran 1n 1.1u uic
                write rrva.raw
            .endc
            .end
        """, 
    }, 
    "run": [
        ["$(NGSPICE)", "-b", "test.cir"], 
        ["$(NGSPICE)", "-b", "testva.cir"], 
        ["$(NGSPICE)", "-b", "testac.cir"], 
        ["$(NGSPICE)", "-b", "testacva.cir"], 
        ["$(NGSPICE)", "-b", "testrr.cir"], 
        ["$(NGSPICE)", "-b", "testrrva.cir"], 
    ], 
    "reltol": 1e-3, 
    "check": [
        {	
            # file, plot index, optional scale
            "file1": ("dc.raw", 0, "v(v-sweep)"), 
            "file2": ("dcva.raw", 0, "v(v-sweep)"), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("v(1)", "v(1)", 1e-6), 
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
                ("v(10)", "v(10)", 1e-6), 
                ("v(20)", "v(20)", 1e-6), 
                ("i(v2)", "i(v2)", 1e-12), 
            ]
        }, 
        {	
            # file, plot index
            "file1": ("noise1.raw", 0), 
            "file2": ("noise1va.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                # ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_d1_rs", "onoise_n1_rs", 1e-60), 
                ("onoise_d1_id", "onoise_n1_id", 1e-60), 
                ("onoise_d1_1overf", "onoise_n1_flicker", 1e-60), 
                ("onoise_d1", "onoise_n1", 1e-60), 
                ("onoise_r1", "onoise_r1", 1e-60), 
            ]
        }, 
        {	
            # file, plot index, optional scale
            # Ngspice OSDI interface does not use DEVpred(). DEVpred() predicts the 
            # model inputs in the first iteration of the NR algorithm by applying 
            # linear extrapolation. Therefore OSDI devices compared to builtin devices 
            # yield slightly different results in Ngspice transient analysis. 
            # All transient comparisons must therefore use interpolation and account 
            # for tolerance. 
            "file1": ("rr.raw", 0, "time"), 
            "file2": ("rrva.raw", 0, "time"), 
            "interpolate": True, 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("i(v1)", "i(v1)", 1e-12), 
            ]
        }, 
    ]
}

def prepare(dstl, config):
    # Struct definitions
    dstl.load("dio/diodefs.h", "defs")
    
    # Parameter definitions
    dstl.load("dio/dio.c", "dev")

    # Instance parameter set
    dstl.load("dio/dioparam.c", "param")

    # Model parameter set
    dstl.load("dio/diompar.c", "mparam")

    # Instance parameter get
    dstl.load("dio/dioask.c", "ask")

    # Model parameter get
    dstl.load("dio/diomask.c", "mask")

    # Setup 
    dstl.load("dio/diosetup.c", "setup")

    # Temp
    dstl.load("dio/diotemp.c", "temp", tree_patches=[
        # Matching forward and reverse current, this loop will be unwrapped
        # Add a warning if matching fails. 
        ("""
            tol=ckt->CKTreltol*cbv;
            xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(1+cbv/(here->DIOtSatCur));
            for(iter=0 ; iter < 25 ; iter++) {
                xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(cbv/
                        (here->DIOtSatCur)+1-xbv/vt);
                xcbv=here->DIOtSatCur *
                        (exp((tBreakdownVoltage-xbv)/(model->DIObrkdEmissionCoeff*vt))-1+xbv/vt);
                if (fabs(xcbv-cbv) <= tol) goto matched;
            }
        """, """
            tol=ckt->CKTreltol*cbv;
            xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*
                log(1+cbv/(here->DIOtSatCur));
            for(iter=0 ; iter < 25 ; iter++) {
                xbv=tBreakdownVoltage-model->DIObrkdEmissionCoeff*vt*log(cbv/
                        (here->DIOtSatCur)+1-xbv/vt);
                xcbv=here->DIOtSatCur *
                        (exp((tBreakdownVoltage-xbv)/(model->DIObrkdEmissionCoeff*vt))-1+xbv/vt);
                if (fabs(xcbv-cbv) <= tol) break;
            }
            if (!(fabs(xcbv-cbv) < tol)) {
                SPfrontEnd->IFerrorf(ERR_WARNING, "unable to match forward and reverse diode regions: bv = %g, ibv = %g", xbv, xcbv);
            }
        """),
    ])

    # Load
    dstl.load("dio/dioload.c", "load", tree_patches=[
        # Store DC current separately before capacitive current is added to it
        # We need it for simple noise analyses where we ignore the dq/dt part 
        # of the current (i.e. in small-signal noise analysis the current is 
        # computed by an operating point analysis thus ignoring dq/dt). 
        (
            "cd=cd+*(ckt->CKTstate0 + here->DIOcapCurrent);", 
            "here->DIOdcCurrent=cd; cd=cd+*(ckt->CKTstate0 + here->DIOcapCurrent);"
        ), 
        # Remove self-heating model input initialization
        (
            "*(ckt->CKTstate0+here->DIOqth) = model->DIOcth0 * delTemp;", 
            ";"
        ), 
    ])

    # Noise
    dstl.load("dio/dionoise.c", "noise", tree_patches=[
        # Use DIOdcCurrent grafted field instead of DIOcurrent state 
        # to get the resistive part of the current 
        (
            "*(ckt->CKTstate0 + inst->DIOcurrent);", 
            "inst->DIOdcCurrent;"
        ), 
    ] if common.config["simplified_noise"]==True else [])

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
    # Remove self-heating references
    sfunc = astlib.func_def(dstl.data["ast"]["setup"], config["setup_func"])
    transform.eliminate_assignments(sfunc, "selfheat")
    transform.eliminate_declarations(sfunc, "selfheat")
    transform.fold_ifs(sfunc, { "selfheat": 0, }, None)
    # Process it
    dstl.process_setup()

    # Temp function
    # Inline DIOtempUpdate
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])
    tupd = astlib.func_def(dstl.data["ast"]["temp"], "DIOtempUpdate")
    transform.inline_function(tupd, tfunc)
    # Process it
    dstl.process_temp()
    # Unroll for loop in DIOtemp
    transform.unroll_for(tfunc)
    
    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Get rid of self-heating
    transform.eliminate_assignments(lfunc, "selfheat")
    transform.eliminate_declarations(lfunc, "selfheat")
    transform.fold_ifs(lfunc, { "selfheat": 0, }, None)
    # Process it
    dstl.process_load()
    
    # Noise function
    nfunc = astlib.func_def(dstl.data["ast"]["noise"], config["noise_func"])
    dstl.process_noise()
    