# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# BSIM3 v3.3.0 configuration and conversion

# NQS model notes
#
#          q_int
#   -------------------
#   |        |        |
#   |        |       | |
# ( ^ ) I   === C    | | G
#   |        |       | |
#   |        |        |
#   -------------------
#          gnd
#
# The NQS model input
#   I = ddt(qcheq)
# where qcheq = -(qbulk+qgate) is the channel surplus charge. 
# 
# The model delays capacitive surplus currect ddt(qcheq). 
#   Delay = C/G
#   C = 1nF
#   G = Gtau_drift + Gtau_diff
# 
# Equilibrium q_int = I/G = ddt(qcheq)/G
# q_int is delay(ddt(qcheq))/G
# 
# Drain surplus charge: dxpart * qcheq
# Source surplus charge: sxpart * qcheq
#
# Drain surplus charge current
#   delay(ddt(dxpart*qcheq)) = dxpart*delay(ddt(qcheq)) = dxpart*q_int*G
# Source surplus charge current
#   delay(ddt(sxpart*qcheq)) = sxpart*q_int*G
# Gate surplus charge current - assume ddt(qbulk)=0 ?
#   delay(ddt(-qcheq-qbulk)) = -q_int*G

import re, importlib, copy
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit, evaluate

def config(**kwargs):
    return {
    "output_preprocessed_code": True, 
    # "stop_after_preprocessing": "param", 
    # Irrelevant variant flags
    "irrelevant_variant_flags": set([
        "simplified_noise"
    ]), 
	# Input files
	"input_files": {
        # tag: file
        "b4geo":  "bsim4/b4geo.c", 
        "defs":   "bsim4/bsim4def.h", 
        "dev":    "bsim4/b4.c",  
        "param":  "bsim4/b4par.c",  
        "mparam": "bsim4/b4mpar.c",  
        "ask":    "bsim4/b4ask.c", 
        "mask":   "bsim4/b4mask.c", 
        "setup":  "bsim4/b4set.c",  
        "temp":   "bsim4/b4temp.c",  
        "load":   "bsim4/b4ld.c", 
		# "noise":  "bsim4/b4noi.c", 
    }, 
	# Tree patches applied to loaded files
	"tree_patches": {
        "setup": [
            # Remove check for noise analysis
            (
"""
for (job = ((TSKtask *)ft_curckt->ci_curTask)->jobs;job;job = job->JOBnextJob) {
    if(strcmp(job->JOBname,"Noise Analysis")==0) {
        noiseAnalGiven = 1;
        break;
    }
}
""", ";"
            ), 
        ],
        "temp": [
            # Remove size dependent parameters structure cleanup
            (
"""
            struct bsim4SizeDependParam *p = model->pSizeDependParamKnot;
            while (p) {
                struct bsim4SizeDependParam *next_p = p->pNext;
                FREE(p);
                p = next_p;
            }
            model->pSizeDependParamKnot = NULL;
            pLastKnot = NULL;
""", 
            ";"
            ), 
            # Remove size dependent parameters lookup
            (
"""
            pSizeDependParamKnot = model->pSizeDependParamKnot;
            Size_Not_Found = 1;
            while ((pSizeDependParamKnot != NULL) && Size_Not_Found) {   
                if ((here->BSIM4l == pSizeDependParamKnot->Length)
                    && (here->BSIM4w == pSizeDependParamKnot->Width)
                    && (here->BSIM4nf == pSizeDependParamKnot->NFinger)) 
                {   
                    Size_Not_Found = 0;
                    here->pParam = pSizeDependParamKnot;
                    pParam = here->pParam; /*bug-fix  */
                } else
                {   
                    pLastKnot = pSizeDependParamKnot;
                    pSizeDependParamKnot = pSizeDependParamKnot->pNext;
                }
            }
""",
            ";"
            ), 
            # Remove size dependent parameters creation
            (
"""
            pParam = TMALLOC(struct bsim4SizeDependParam, 1);
            if (pLastKnot == NULL)
                model->pSizeDependParamKnot = pParam;
            else
                pLastKnot->pNext = pParam;
            pParam->pNext = NULL;
            here->pParam = pParam;
""",
            ";"
            ),
            # No need to do return after $fatal()
            ( "return(E_BADPARM);", ";" ), 
            # Conditions allowing printing messages only outside sensitivity analysis 
            # must always be true because we never do any sensitivity stuff. 
            ( "(!ckt->CKTcurJob) || (ckt->CKTcurJob->JOBtype < 9);", "1;" ), 
            # Remove check
            # TODO someday, but must have an option to skip it, because it takes a lot of time
            ( "BSIM4checkModel(model, here, ckt);", "0;" )
        ], 
		"load": [
			# For BSIM4rgateMod==3 a NIintegrate() is called conditionally
            # Make it unconditional
            (
"""
            if (here->BSIM4rgateMod == 3)
            {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qgmid);
                if (error) return(error);
            }
""", 
"""
            {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qgmid);
                if (error) return(error);
            }
"""
            ),      
            # Make sure to initialize BSIM4qgmid if BSIM4rgateMod==3 is false
            # because ddt() is always applied
            (
"""
            if (here->BSIM4rgateMod == 3)
                *(ckt->CKTstate0 + here->BSIM4qgmid) = qgmid;
""", 
"""
            if (here->BSIM4rgateMod == 3)
                *(ckt->CKTstate0 + here->BSIM4qgmid) = qgmid;
            else 
                *(ckt->CKTstate0 + here->BSIM4qgmid) = 0;
"""         ),
            # For BSIM4rbodyMod enabled a NIintegrate() is called conditionally
            # Make it unconditional
            (
"""
            if (here->BSIM4rbodyMod)
            {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qbs);
                if (error) 
                    return(error);
                error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qbd);
                if (error) 
                    return(error);
            }
""", 
"""
            {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qbs);
                if (error) 
                    return(error);
                error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qbd);
                if (error) 
                    return(error);
            }
"""
            ), 
            # Initialize BSIM4qbs and BSIM4qbd if BSIM4rbodyMod is not enabled
            # because ddt() is always applied
            # Insert before first assignment to BSIM4qbs, BSIM4qbd
            (
"""
            MJSWGD = model->BSIM4DbulkJctGateSideGradingCoeff;
""",
"""
            MJSWGD = model->BSIM4DbulkJctGateSideGradingCoeff;
            if (!here->BSIM4rbodyMod) {
                *(ckt->CKTstate0 + here->BSIM4qbs) = 0;
                *(ckt->CKTstate0 + here->BSIM4qbd) = 0;
            }
"""  
            ),
            # For BSIM4trnqsMod or BSIM4acnqsMod the NIintegrate() is called conditionally
            # Make it unconditional
            # Handle initialization of BSIM4qcheq because ddt() is always applied
            # if (ByPass) goto finished1; is a kludge that forces the pycparser to 
            # keep label finished1 (labels without gotos to them are dropped). 
            # Later due to false constant condition (ByPass=0) the if will be dropped. 
            (
"""
            if ((here->BSIM4trnqsMod) || (here->BSIM4acnqsMod))
            {   here->BSIM4qchqs = qcheq = -(qbulk + qgate);
                here->BSIM4cqgb = -(here->BSIM4cggb + here->BSIM4cbgb);
                here->BSIM4cqdb = -(here->BSIM4cgdb + here->BSIM4cbdb);
                here->BSIM4cqsb = -(here->BSIM4cgsb + here->BSIM4cbsb);
                here->BSIM4cqbb = -(here->BSIM4cqgb + here->BSIM4cqdb + here->BSIM4cqsb);

                CoxWL = model->BSIM4coxe * pParam->BSIM4weffCV * here->BSIM4nf * pParam->BSIM4leffCV;
                T1 = here->BSIM4gcrg / CoxWL; /* 1 / tau */
                here->BSIM4gtau = T1 * ScalingFactor;

                if (here->BSIM4acnqsMod)
                    here->BSIM4taunet = 1.0 / T1;

                *(ckt->CKTstate0 + here->BSIM4qcheq) = qcheq;
                if (ckt->CKTmode & MODEINITTRAN)
                    *(ckt->CKTstate1 + here->BSIM4qcheq) = *(ckt->CKTstate0 + here->BSIM4qcheq);
                if (here->BSIM4trnqsMod)
                {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qcheq);
                    if (error)
                        return(error);
                }
            }
""",
"""
            if ((here->BSIM4trnqsMod) || (here->BSIM4acnqsMod))
            {   here->BSIM4qchqs = qcheq = -(qbulk + qgate);
                here->BSIM4cqgb = -(here->BSIM4cggb + here->BSIM4cbgb);
                here->BSIM4cqdb = -(here->BSIM4cgdb + here->BSIM4cbdb);
                here->BSIM4cqsb = -(here->BSIM4cgsb + here->BSIM4cbsb);
                here->BSIM4cqbb = -(here->BSIM4cqgb + here->BSIM4cqdb + here->BSIM4cqsb);

                CoxWL = model->BSIM4coxe * pParam->BSIM4weffCV * here->BSIM4nf * pParam->BSIM4leffCV;
                T1 = here->BSIM4gcrg / CoxWL; /* 1 / tau */
                here->BSIM4gtau = T1 * ScalingFactor;

                if (here->BSIM4acnqsMod)
                    here->BSIM4taunet = 1.0 / T1;

                *(ckt->CKTstate0 + here->BSIM4qcheq) = qcheq;
                if (ckt->CKTmode & MODEINITTRAN)
                    *(ckt->CKTstate1 + here->BSIM4qcheq) = *(ckt->CKTstate0 + here->BSIM4qcheq);
                
            } 
            if (ByPass) goto finished1;
            finished1:
            if (!here->BSIM4trnqsMod) {
                *(ckt->CKTstate0 + here->BSIM4qcheq) = 0;
            }

            {   error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qcheq);
                if (error)
                    return(error);
            }
"""
            ),
            # Another block with conditional NIintegrate() call based on BSIM4trnsqMod
            # Initialize BSIM4qcdump if BSIM4trnqsMod is not enabled 
            # because ddt() is always applied
            (
"""
            if (here->BSIM4trnqsMod)
            {   *(ckt->CKTstate0 + here->BSIM4qcdump) = qdef * ScalingFactor;
                if (ckt->CKTmode & MODEINITTRAN)
                    *(ckt->CKTstate1 + here->BSIM4qcdump) = *(ckt->CKTstate0 + here->BSIM4qcdump);
                error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qcdump);
                if (error)
                    return(error);
            }
""",
"""
            if (here->BSIM4trnqsMod)
            {   *(ckt->CKTstate0 + here->BSIM4qcdump) = qdef * ScalingFactor;
                if (ckt->CKTmode & MODEINITTRAN)
                    *(ckt->CKTstate1 + here->BSIM4qcdump) = *(ckt->CKTstate0 + here->BSIM4qcdump);
            } else {
                *(ckt->CKTstate0 + here->BSIM4qcdump) = 0;
            }
            error = NIintegrate(ckt, &geq, &ceq, 0.0, here->BSIM4qcdump);
            if (error)
                return(error);
"""
            ),
		], 
		"noise": []
	}, 
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NMOS (1) or PMOS (-1). 

Instance parameters nqsmod, acnqsmod, trnqsmod, rbodymod, rgatemod, 
geomod, rgeomod, cgso, cgdo, cgbo, xgw, ngcon, rbdb, rbsb, rbpb, 
rbps, rbpd, and min were prefixed with instance_ (i.e. nqsmod was 
renamed to instance_nqsmod). 

Parameters ic, icvds, icvgs, and icvbs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 

Parameters acnqsmod and instance_acnqsmod have no effect because 
Verilog-A does not provide frequency domain modelling for ac analysis. 
The NQS model always uses lumped approximation. Verilog-A provides 
$absdelay() which could model NQS effects in both time and frequency 
domain but is not supported by OpenVAF. Implementations of $absdelay() 
use a lot of memory for storing past samples, and are thus not 
appropriate for simulating circuits with many transistors. 
""", 
    "va_file": "bsim4v8.va", 
    "va_module": "sp_bsim4v8", 
    # Verilog-A terminal names
    "terminals": [ 
        "d", 
        "g", 
        "s", 
        "b"
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "drain": "d_int", 
        "gate": "g_int", 
        "midgate": "gmid_int", 
        "source": "s_int", 
        "body": "b_int", 
        "dbody": "db_int", 
        "sbody": "sb_int", 
        "charge": "q_int"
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
        "mod": [ "model", "m", "defs", "BSIM4model" ], 
        "inst": [ "instance", "i", "defs", "BSIM4instance" ], 
        "b4sd": [ "size dependent parameters", "sd", "defs", "bsim4SizeDependParam" ], 
    },
	# Graft c namespace entries
    "graft_cname": {
        "mod": [
			# JFETtype was removed when we ignored njf and pjf parameters
			("int", "BSIM4type"), 
		], 
        "temp": [
            ("int", ("createnode_d", 0)), 
            ("int", ("createnode_s", 0)), 
        ], 
        "noise": [
            ("double", ("sne_retval", 0)), 
        ], 
    }, 
    # Model and instance parameters table
    "model_params_table": "BSIM4mPTable", 
    "instance_params_table": "BSIM4pTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [], 
        "mpar": [
            re.compile("^nmos$"), 
            re.compile("^pmos$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^m$"), re.compile("^off$"), 
            re.compile("^icv.s"), re.compile("^ic$"), # No initial condition
        ]+([
            # Opvars that might add implicit equations
            re.compile("^cqd$"), 
            re.compile("^cqg$"), 
            re.compile("^cqb$"), 
        ] if kwargs["opvars_intnodes"]==False else []), 
        "inst": [
        ], 
        "temp": [
        ], 
        "load": [
            # Declarations and assignments will be removed
            re.compile("^m$"), 
            re.compile("^delvbd$"), 
            re.compile("^delvdbd$"), 
            re.compile("^delvgd$"), 
            re.compile("^delvged$"), 
            re.compile("^delvgmd$"), 
            re.compile("^delvds$"), 
            re.compile("^delvgs$"), 
            re.compile("^delvges$"), 
            re.compile("^delvgms$"), 
            re.compile("^delvbs$"), 
            re.compile("^delvdbs$"), 
            re.compile("^delvsbs$"), 
            re.compile("^delvses$"), 
            re.compile("^vdedo$"), 
            re.compile("^delvdes$"), 
            re.compile("^delvded$"), 
            re.compile("^delvbd_jct$"), 
            re.compile("^delvbs_jct$"), 
            re.compile("^Idtot$"), 
            re.compile("^cdhat$"), 
            re.compile("^Ibtot$"), 
            re.compile("^cbhat$"), 
            re.compile("^Igstot$"), 
            re.compile("^cgshat$"), 
            re.compile("^Igdtot$"), 
            re.compile("^cgdhat$"), 
            re.compile("^Igbtot$"), 
            re.compile("^cgbhat$"), 
            re.compile("^Isestot$"), 
            re.compile("^cseshat$"), 
            re.compile("^Idedtot$"), 
            re.compile("^cdedhat$"), 
            # Conductances corresponding to capacitances obtained via numerical differentiation. 
            # We don't need these as they will be eliminated from residuals anyway. 
            re.compile("^gcgmgmb$"), 
            re.compile("^gcgmdb$"), 
            re.compile("^gcgmsb$"), 
            re.compile("^gcgmbb$"), 
            re.compile("^gcdgmb$"), 
            re.compile("^gcsgmb$"), 
            re.compile("^gcbgmb$"), 
            re.compile("^gcggb$"), 
            re.compile("^gcgdb$"), 
            re.compile("^gcgsb$"), 
            re.compile("^gcgbb$"), 
            re.compile("^gcdgb$"), 
            re.compile("^gcsgb$"), 
            re.compile("^gcbgb$"), 
            re.compile("^gcddb$"), 
            re.compile("^gcdsb$"), 
            re.compile("^gcsdb$"), 
            re.compile("^gcssb$"), 
            re.compile("^gcdbb$"), 
            re.compile("^gcsbb$"), 
            re.compile("^gcbdb$"), 
            re.compile("^gcbsb$"), 
            re.compile("^gcdbdb$"), 
            re.compile("^gcsbsb$"), 
            re.compile("^gcbbb$"), 
            # These do not appear in residuals. 
            # Linear resistors obtained via numerical differentiation. 
            re.compile("^gcqgb$"), #
            re.compile("^gcqdb$"), #
            re.compile("^gcqsb$"), #
            re.compile("^gcqbb$"), #
            re.compile("^gqdef$"), #
            # Numerical differentiation coefficient 
            re.compile("^ag0$"), 
            # ByPass flag wil be removed with if folding (assume 0)
            re.compile("^ByPass$"), 
        ],
        "noise": [
            re.compile("^m$"), 
        ]
    }, 
    # Parameter renaming
    "instance_params_rename": {
        "nqsmod": "instance_nqsmod", 
        "acnqsmod": "instance_acnqsmod", 
        "trnqsmod": "instance_trnqsmod", 
        "rbodymod": "instance_rbodymod", 
        "rgatemod": "instance_rgatemod", 
        "geomod": "instance_geomod", 
        "rgeomod": "instance_rgeomod", 
        "cgso": "c_gso", 
        "cgdo": "c_gdo", 
        "cgbo": "c_gbo", 
        "xgw": "instance_xgw", 
        "ngcon": "instance_ngcon", 
        "rbdb": "instance_rbdb", 
        "rbsb": "instance_rbsb", 
        "rbpb": "instance_rbpb", 
        "rbps": "instance_rbps", 
        "rbpd": "instance_rbpd", 
        "min": "instance_min"
    }, 
    "model_params_rename": {
    }, 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "N-type (1) or P-type (-1)", 
            "type": "int", 
            "opvar": False, 
            "default": "1",
            "member_name" : "BSIM4type", 
            "vascript": "BSIM4type = type;", 
        }, 
    },
    "graft_instance_params": {
    }, 
    # Function names
    "instance_param_write_func": "BSIM4param",
    "model_param_write_func": "BSIM4mParam", 
    "instance_param_read_func": "BSIM4ask", 
    "model_param_read_func": "BSIM4mAsk", 
    "setup_func": "BSIM4setup", 
    "temp_func": "BSIM4temp", 
    "load_func": "BSIM4load", 
    "noise_func": "BSIM4noise", 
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
    "tag_react_model": False, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(g, s_int) and V(g, d_int) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
/* Previous vgs, vds, vbs, vges, vgms, vdbs, vsbs, vses, and vdes */
[#state,BSIM4vgs#] = [#mod,BSIM4type#] * $limit(V(g_int, s_int), DEVlimitOldGet);
[#state,BSIM4vds#] = [#mod,BSIM4type#] * $limit(V(d_int, s_int), DEVlimitOldGet);
[#state,BSIM4vbs#] = [#mod,BSIM4type#] * $limit(V(b_int, s_int), DEVlimitOldGet);
[#state,BSIM4vges#] = [#mod,BSIM4type#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,BSIM4vgms#] = [#mod,BSIM4type#] * $limit(V(gmid_int, s_int), DEVlimitOldGet);
[#state,BSIM4vdbs#] = [#mod,BSIM4type#] * $limit(V(db_int, s_int), DEVlimitOldGet);
[#state,BSIM4vsbs#] = [#mod,BSIM4type#] * $limit(V(sb_int, s_int), DEVlimitOldGet);
[#state,BSIM4vses#] = [#mod,BSIM4type#] * $limit(V(s, s_int), DEVlimitOldGet);
[#state,BSIM4vdes#] = [#mod,BSIM4type#] * $limit(V(d, s_int), DEVlimitOldGet);

/* Previous values copmputed from stored previous values */
[#load,0,vgdo#] = [#state,BSIM4vgs#] - [#state,BSIM4vds#];
[#load,0,vgedo#] = [#state,BSIM4vges#] - [#state,BSIM4vds#];
[#load,0,vgmdo#] = [#state,BSIM4vgms#] - [#state,BSIM4vds#];

/* Current unlimited values computed from values obtain from RHS */
[#load,0,vbd#] = [#load,0,vbs#] - [#load,0,vds#];
[#load,0,vdbd#] = [#load,0,vdbs#] - [#load,0,vds#];
[#load,0,vgd#] = [#load,0,vgs#] - [#load,0,vds#];
[#load,0,vged#] = [#load,0,vges#] - [#load,0,vds#];
[#load,0,vgmd#] = [#load,0,vgms#] - [#load,0,vds#];

[#inst,BSIM4von#] = [#mod,BSIM4type#] * [#inst,BSIM4vth0#];
        """, 
        # Stores the new state of V(g, s_int) and V(g, d_int) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vds#] = 0.1;
    [#load,0,vdes#] = 0.11;
    [#load,0,vses#] = -0.01;
    [#load,0,vgs#] = [#mod,BSIM4type#] * [#inst,BSIM4vth0#] + 0.1;
    [#load,0,vges#] = [#mod,BSIM4type#] * [#inst,BSIM4vth0#] + 0.1;
    [#load,0,vgms#] = [#mod,BSIM4type#] * [#inst,BSIM4vth0#] + 0.1;
    [#load,0,vbs#] = 0;
    [#load,0,vdbs#] = 0;
    [#load,0,vsbs#] = 0;
end

[#load,0,vgs#] = [#mod,BSIM4type#] * $limit(V(g_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vgs#], [#load,0,limited#]);
[#load,0,vds#] = [#mod,BSIM4type#] * $limit(V(d_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vds#], [#load,0,limited#]);
[#load,0,vbs#] = [#mod,BSIM4type#] * $limit(V(b_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vbs#], [#load,0,limited#]);
[#load,0,vges#] = [#mod,BSIM4type#] * $limit(V(g, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vges#], [#load,0,limited#]);
[#load,0,vgms#] = [#mod,BSIM4type#] * $limit(V(gmid_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vgms#], [#load,0,limited#]);
[#load,0,vdbs#] = [#mod,BSIM4type#] * $limit(V(db_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vdbs#], [#load,0,limited#]);
[#load,0,vsbs#] = [#mod,BSIM4type#] * $limit(V(sb_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vsbs#], [#load,0,limited#]);
[#load,0,vses#] = [#mod,BSIM4type#] * $limit(V(s_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vses#], [#load,0,limited#]);
[#load,0,vdes#] = [#mod,BSIM4type#] * $limit(V(d_int, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vdes#], [#load,0,limited#]);
        """, 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "BSIM4setup" ), 
        ( "temp", "BSIM4temp" ), 
        ( "load", "BSIM4load" ), 
        # ( "noise", "BSIM4noise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {
        ( "load", "BSIM3load" ): """
if ([#inst,BSIM3nqsMod#]) begin
    I(q_int) <+ [#inst,BSIM3gtau#] * V(q_int);
    I(d_int) <+ [#load,0,dxpart#] * [#inst,BSIM3gtau#] * V(q_int);
    I(s_int) <+ [#load,0,sxpart#] * [#inst,BSIM3gtau#] * V(q_int);
    I(g) <+ - [#inst,BSIM3gtau#] * V(q_int);
end
""", 
    }, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {
        # ("CKTgmin", "lconst"), 
    }, 
    # Jacobian terms to ignore (not removed from residuals)
    "exclude_jacobian_terms" : [
        ("load", "dxpart", 0), 
        ("load", "sxpart", 0), 
        ("load", "T1", 0), 
    ], 
    # Jacobian terms that will be considered linear (added to residuals)
    # Even if such term appears in residual expression (should be nonlinear)
    # it is still considered linear. 
    "linear_jacobian_terms": [
        ("inst", "BSIM4sourceConductance"), 
        ("inst", "BSIM4drainConductance"), 
        # ("inst", "BSIM3gbs"), 
        # ("inst", "BSIM3gbd"), 

        #("inst", "BSIM3gtau"), 

        #("load", "FwdSum", 0), 
        #("load", "RevSum", 0), 

        # Unsure about these
        #("load", "ggtb", 0), 
        #("load", "ggtd", 0), 
        #("load", "ggtg", 0), 
        #("load", "ggts", 0), 

        # ("load", "ddxpart_dVb", 0), 
        # ("load", "ddxpart_dVd", 0), 
        # ("load", "ddxpart_dVs", 0), 
        # ("load", "ddxpart_dVg", 0), 

        # ("load", "dsxpart_dVb", 0), 
        # ("load", "dsxpart_dVd", 0), 
        # ("load", "dsxpart_dVg", 0), 
        # ("load", "dsxpart_dVs", 0), 

        # ("load", "gbbdp", 0), 
        # ("load", "gbbsp", 0), 
        # ("load", "gbdpb", 0), 
        # ("load", "gbdpdp", 0), 
        # ("load", "gbdpg", 0), 
        # ("load", "gbdpsp", 0), 
        # ("load", "gbspb", 0), 
        # ("load", "gbspdp", 0), 
        # ("load", "gbspg", 0), 
        # ("load", "gbspsp", 0), 
    ], 
    # After Jacobian term classification is done some terms are marked as 
    # linear and some as nonlinear. These terms will be reclassified as 
    # nonlinear regardless of how they were classified by the converter. 
    "nonlinear_jacobian_terms": [
        # ("inst", "BSIM4gtau"), 
        # 
        # ("inst", "BSIM4gbs"), 
        # ("inst", "BSIM4gbd"), 
        # 
        # ("load", "FwdSum", 0), 
        # ("load", "RevSum", 0), 
# 
        # # Not sure, better treat them as linear
        # ("load", "ggtd", 0), 
        # ("load", "ggtg", 0), 
        # ("load", "ggts", 0), 
        # ("load", "ggtb", 0), 
        # 
        # # Definitely nonlinear, T1*term, where T1 is qdef*... 
        # # and qdef is the NQS charge node voltage 
        # ("load", "ddxpart_dVb", 0), 
        # ("load", "ddxpart_dVd", 0), 
        # ("load", "ddxpart_dVs", 0), 
        # ("load", "ddxpart_dVg", 0), 
# 
        # ("load", "dsxpart_dVb", 0), 
        # ("load", "dsxpart_dVd", 0), 
        # ("load", "dsxpart_dVg", 0), 
        # ("load", "dsxpart_dVs", 0), 
# 
        # ("load", "gbbdp", 0), 
        # ("load", "gbbsp", 0), 
        # ("load", "gbdpb", 0), 
        # ("load", "gbdpdp", 0), 
        # ("load", "gbdpg", 0), 
        # ("load", "gbdpsp", 0), 
        # ("load", "gbspb", 0), 
        # ("load", "gbspdp", 0), 
        # ("load", "gbspg", 0), 
        # ("load", "gbspsp", 0), 
        
    ], 
    # Assignments to these variables should not be processed for nonlinear Jacobian term removal
    "exclude_assignments" : [
        # ("load", "T0", 0), 
        # ("load", "T1", 0), 
    ], 
    # Noise source merging (name, type)
    # Type can be either flicker or white. 
    "merge_noise": {
        "flicker": "flicker", 
    },
}

validation = {
    "forceplot": False, 
    "files": {
        "models.inc": """
            // model = bsim3v3
            // Berkeley Spice Compatibility 
            // Lmin= .35 Lmax= 20 Wmin= .6 Wmax= 20

            .model n1 nmos level=49 version=3.3.0
            + tnom=27.0
            + nqsmod=1 acnqsmod=0 elm=3
            + capmod=3 
            + nch= 2.498e+17  tox=9e-09 xj=1.00000e-07
            + lint=9.36e-8 wint=1.47e-7
            + lintnoi=1e-9
            + vth0= 0.6322    k1= 0.756  k2= -3.83e-2  k3= -2.612 
            + dvt0= 2.812  dvt1= 0.462  dvt2=-9.17e-2 
            + nlx= 3.52291e-08  w0= 1.163e-6 
            + k3b= 2.233 
            + vsat= 86301.58  ua= 6.47e-9  ub= 4.23e-18  uc=-4.706281e-11 
            + rdsw= 650  u0= 388.3203 wr=1
            + a0= 0.3496967 ags=0.1    b0=0.546    b1= 1   
            + dwg = -6.0e-09 dwb = -3.56e-09 prwb = -0.213
            + keta=-3.605872e-02  a1= 2.778747e-02  a2= 0.9 
            + voff=-6.735529e-02  nfactor= 1.139926  cit= 1.622527e-04 
            + cdsc=-2.147181e-05   
            + cdscb= 0  dvt0w =  0 dvt1w =  0 dvt2w =  0 
            + cdscd =  0 prwg =  0 
            + eta0= 1.0281729e-02  etab=-5.042203e-03 
            + dsub= 0.31871233 
            + pclm= 1.114846  pdiblc1= 2.45357e-03  pdiblc2= 6.406289e-03 
            + drout= 0.31871233  pscbe1= 5000000  pscbe2= 5e-09 pdiblcb = -0.234
            + pvag= 0 delta=0.01
            + wl =  0 ww = -1.420242e-09 wwl =  0 
            + wln =  0 wwn =  0.2613948 ll =  1.300902e-10 
            + lw =  0 lwl =  0 lln =  0.316394 
            + lwn =  0
            + kt1=-0.3  kt2=-0.051 
            + at= 22400 
            + ute=-1.48 
            + ua1= 3.31e-10  ub1= 2.61e-19 uc1= -3.42e-10 
            + kt1l=0  prt=764.3
            + kf=0.032f af=1 
            + rsh=7
            
            .model p1 pmos level=49 version=3.3.0
            + tnom=27.0
            + nqsmod=1 acnqsmod=0 elm=3
            + nch= 3.533024e+17  tox=9e-09 xj=1.00000e-07
            + lint=6.23e-8 wint=1.22e-7
            + lintnoi=1e-9
            + vth0=-.6732829 k1= .8362093  k2=-8.606622e-02  k3= 1.82 
            + dvt0= 1.903801  dvt1= .5333922  dvt2=-.1862677 
            + nlx= 1.28e-8  w0= 2.1e-6 
            + k3b= -0.24 prwg=-0.001 prwb=-0.323 
            + vsat= 103503.2  ua= 1.39995e-09  ub= 1.e-19  uc=-2.73e-11 
            + rdsw= 460  u0= 138.7609 
            + a0= .4716551 ags=0.12 
            + keta=-1.871516e-03  a1= .3417965  a2= 0.83 
            + voff=-.074182  nfactor= 1.54389  cit=-1.015667e-03 
            + cdsc= 8.937517e-04 
            + cdscb= 1.45e-4  cdscd=1.04e-4
            + dvt0w=0.232 dvt1w=4.5e6 dvt2w=-0.0023
            + eta0= 6.024776e-02  etab=-4.64593e-03 
            + dsub= .23222404 
            + pclm= .989  pdiblc1= 2.07418e-02  pdiblc2= 1.33813e-3 
            + drout= .3222404  pscbe1= 118000  pscbe2= 1e-09 
            + pvag= 0 
            + kt1= -0.25  kt2= -0.032 prt=64.5 
            + at= 33000 
            + ute= -1.5 
            + ua1= 4.312e-9 ub1= 6.65e-19  uc1= 0 
            + kt1l=0
            + kf=0.032f af=1 
            + rsh=7
        """, 
        "modelsva.inc": """
            // model = bsim3v3
            // Berkeley Spice Compatibility 
            // Lmin= .35 Lmax= 20 Wmin= .6 Wmax= 20

            .model n1 sp_bsim3v30 type=1
            + tnom=27.0
            + nqsmod=1 acnqsmod=0 elm=3
            + capmod=3 
            + nch= 2.498e+17  tox=9e-09 xj=1.00000e-07
            + lint=9.36e-8 wint=1.47e-7
            + lintnoi=1e-9
            + vth0= 0.6322    k1= 0.756  k2= -3.83e-2  k3= -2.612 
            + dvt0= 2.812  dvt1= 0.462  dvt2=-9.17e-2 
            + nlx= 3.52291e-08  w0= 1.163e-6 
            + k3b= 2.233 
            + vsat= 86301.58  ua= 6.47e-9  ub= 4.23e-18  uc=-4.706281e-11 
            + rdsw= 650  u0= 388.3203 wr=1
            + a0= 0.3496967 ags=0.1    b0=0.546    b1= 1   
            + dwg = -6.0e-09 dwb = -3.56e-09 prwb = -0.213
            + keta=-3.605872e-02  a1= 2.778747e-02  a2= 0.9 
            + voff=-6.735529e-02  nfactor= 1.139926  cit= 1.622527e-04 
            + cdsc=-2.147181e-05   
            + cdscb= 0  dvt0w =  0 dvt1w =  0 dvt2w =  0 
            + cdscd =  0 prwg =  0 
            + eta0= 1.0281729e-02  etab=-5.042203e-03 
            + dsub= 0.31871233 
            + pclm= 1.114846  pdiblc1= 2.45357e-03  pdiblc2= 6.406289e-03 
            + drout= 0.31871233  pscbe1= 5000000  pscbe2= 5e-09 pdiblcb = -0.234
            + pvag= 0 delta=0.01
            + wl =  0 ww = -1.420242e-09 wwl =  0 
            + wln =  0 wwn =  0.2613948 ll =  1.300902e-10 
            + lw =  0 lwl =  0 lln =  0.316394 
            + lwn =  0
            + kt1=-0.3  kt2=-0.051 
            + at= 22400 
            + ute=-1.48 
            + ua1= 3.31e-10  ub1= 2.61e-19 uc1= -3.42e-10 
            + kt1l=0  prt=764.3
            + kf=0.032f af=1 
            + rsh=7
            
            .model p1 sp_bsim3v30 type=-1
            + tnom=27.0
            + nqsmod=1 acnqsmod=0 elm=3
            + nch= 3.533024e+17  tox=9e-09 xj=1.00000e-07
            + lint=6.23e-8 wint=1.22e-7
            + lintnoi=1e-9
            + vth0=-.6732829 k1= .8362093  k2=-8.606622e-02  k3= 1.82 
            + dvt0= 1.903801  dvt1= .5333922  dvt2=-.1862677 
            + nlx= 1.28e-8  w0= 2.1e-6 
            + k3b= -0.24 prwg=-0.001 prwb=-0.323 
            + vsat= 103503.2  ua= 1.39995e-09  ub= 1.e-19  uc=-2.73e-11 
            + rdsw= 460  u0= 138.7609 
            + a0= .4716551 ags=0.12 
            + keta=-1.871516e-03  a1= .3417965  a2= 0.83 
            + voff=-.074182  nfactor= 1.54389  cit=-1.015667e-03 
            + cdsc= 8.937517e-04 
            + cdscb= 1.45e-4  cdscd=1.04e-4
            + dvt0w=0.232 dvt1w=4.5e6 dvt2w=-0.0023
            + eta0= 6.024776e-02  etab=-4.64593e-03 
            + dsub= .23222404 
            + pclm= .989  pdiblc1= 2.07418e-02  pdiblc2= 1.33813e-3 
            + drout= .3222404  pscbe1= 118000  pscbe2= 1e-09 
            + pvag= 0 
            + kt1= -0.25  kt2= -0.032 prt=64.5 
            + at= 33000 
            + ute= -1.5 
            + ua1= 4.312e-9 ub1= 6.65e-19  uc1= 0 
            + kt1l=0
            + kf=0.032f af=1 
            + rsh=7
        """, 
        "testn.cir": """
            * DC
            .include models.inc
            m1 d g 0 b n1 w=10u l=0.35u m=1 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds -0.5 3.5 0.1 vgs 0 3.5 0.5 
                *dc vds 3.5 3.5 0.1 vgs 1 1 0.5 
                write dcn.raw
                dc vgs 0 3.5 0.05 vbs 0.0 -3 -0.5
                write dcgbn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .include modelsva.inc
            n1 d g 0 b n1 w=10u l=0.35u _mfactor=1 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                dc vds -0.5 3.5 0.1 vgs 0 3.5 0.5 
                *dc vds 3.5 3.5 0.1 vgs 1 1 0.5 
                write dcnva.raw
                dc vgs 0 3.5 0.05 vbs 0.0 -3 -0.5
                write dcgbnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .include models.inc
            m1 d g 0 b p1 m=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=-0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 0.5 -3.5 -0.1 vgs 0 -3.5 -0.5 
                write dcp.raw
                dc vgs 0 -3.5 -0.05 vbs 0.0 3 0.5
                write dcgbp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .include modelsva.inc
            n1 d g 0 b p1 _mfactor=2 nrs=1 nrd=1
            vgs g 0 dc=0
            vds d 0 dc=-0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                dc vds 0.5 -3.5 -0.1 vgs 0 -3.5 -0.5 
                write dcpva.raw
                dc vgs 0 -3.5 -0.05 vbs 0.0 3 0.5
                write dcgbpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .include models.inc
            vdd vdd 0 dc=1.8
            m1 3 2 0 0 n1 l=1u w=2u m=2 nrs=1 nrd=1
            rsource 1 2 100k
            rload 3 vdd 25k
            vin 1 0 ac 1 sin 1.2 10m 100meg
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                tran 10p 40n 10p uic
                write trann.raw
                ac dec 50 10 1t
                write acn.raw
                noise v(3) vin dec 50 10 1t 1
                setplot noise1
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .include modelsva.inc
            vdd vdd 0 dc=1.8
            n1 3 2 0 0 n1 l=1u w=2u _mfactor=2 nrs=1 nrd=1
            rsource 1 2 100k
            rload 3 vdd 25k
            vin 1 0 ac 1 sin 1.2 10m 100meg
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                tran 10p 40n 10p uic
                write trannva.raw
                ac dec 50 10 1t
                write acnva.raw
                noise v(3) vin dec 50 10 1t 1
                setplot noise1
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .include models.inc
            vdd vdd 0 dc=1.8
            m1 3 2 vdd vdd p1 l=1u w=2u m=2 nrs=1 nrd=1
            rsource 1 2 100k
            rload 3 0 25k
            vin 1 0 ac 1 sin 0.4 10m 100meg
            .options reltol=1e-10 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                tran 10p 40n 10p uic
                write tranp.raw
                ac dec 50 10 1t
                write acp.raw
                noise v(3) vin dec 50 10 1t 1
                setplot noise1
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .include modelsva.inc
            vdd vdd 0 dc=1.8
            n1 3 2 vdd vdd p1 l=1u w=2u _mfactor=2 nrs=1 nrd=1
            rsource 1 2 100k
            rload 3 0 25k
            vin 1 0 ac 1 sin 0.4 10m 100meg
            .options reltol=1e-10 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                tran 10p 40n 10p uic
                write tranpva.raw
                ac dec 50 10 1t
                write acpva.raw
                noise v(3) vin dec 50 10 1t 1
                setplot noise1
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testinv.cir": """
            * Inverter
            .include models.inc
            m1 out in 0 0 n1 l=0.35u w=10.0u m=2 nrs=1 nrd=1
            m2 out in d d p1 l=0.35u w=10.0u m=2 nrs=1 nrd=1
            vdd d 0 dc 2.0
            vin in 0 dc 0 pulse 0 2 10n 2n 2n 10n 20n
            .options method=gear reltol=2e-8 itl4=50
            .control
                set filetype=binary
                tran 10p 60n 0 10p 
                write traninv.raw
                *rusage all
            .endc
            .end
        """, 
        "testinvva.cir": """
            * Inverter - Verilog-A
            .include modelsva.inc
            n1 out in 0 0 n1 l=0.35u w=10.0u _mfactor=2 nrs=1 nrd=1
            n2 out in d d p1 l=0.35u w=10.0u _mfactor=2 nrs=1 nrd=1
            vdd d 0 dc 2.0
            vin in 0 dc 0 pulse 0 2 10n 2n 2n 10n 20n
            .options method=gear reltol=2e-8 abstol=1e-16 itl4=50
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                tran 10p 60n 0 10p 
                write traninvva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnqs.cir": """
            * NQS model
            .model nch nmos level=49 cgso=0 cgdo=0 cgsl=0 cgdl=0 cf=0 cgbo=0

            vg1 0 g1 pulse 5 -5 1m 10
            vg2 0 g2 pulse 5 -5 1m 10

            m_qs  0 g1 0 0 nch w=10.0u l=5.0u m=2 nqsmod=0
            m_nqs 0 g2 0 0 nch w=10.0u l=5.0u m=2 nqsmod=1
            .options method=gear reltol=1e-8 abstol=1e-16 itl4=50
            .control
                set filetype=binary
                tran 5m 10 1m 2m
                write trannqs.raw
                *rusage all
            .endc
            .end
        """, 
        "testnqsva.cir": """
            * NQS model
            .model nch sp_bsim3v30 type=1 cgso=0 cgdo=0 cgsl=0 cgdl=0 cf=0 cgbo=0

            vg1 0 g1 pulse 5 -5 1m 10
            vg2 0 g2 pulse 5 -5 1m 10

            n_qs  0 g1 0 0 nch w=10.0u l=5.0u _mfactor=2 instance_nqsmod=0
            n_nqs 0 g2 0 0 nch w=10.0u l=5.0u _mfactor=2 instance_nqsmod=1
            .options method=gear reltol=1e-7 itl4=50
            .control
                pre_osdi bsim3v30.osdi
                set filetype=binary
                tran 5m 10 1m 2m
                write trannqsva.raw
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
        ["$(NGSPICE)", "-b", "testnqs.cir"], 
        ["$(NGSPICE)", "-b", "testnqsva.cir"], 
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
            # file, plot index, optional scale
            "file1": ("dcgbn.raw", 0), 
            "file2": ("dcgbnva.raw", 0), 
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
            # file, plot index, optional scale
            "file1": ("dcgbp.raw", 0), 
            "file2": ("dcgbpva.raw", 0), 
            "vectors": [ 
                # (vector in file1, vector in file2, abstol)
                ("i(vds)", "i(vds)", 1e-12), 
            ]
        }, 
        {	
            "file1": ("trann.raw", 0, "time"), 
            "file2": ("trannva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(3)", "v(3)", 1e-6, {"tolref": "global"}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global"}), 
            ]
        },
        {	
            "file1": ("acn.raw", 0), 
            "file2": ("acnva.raw", 0), 
            "vectors": [ 
                ("v(3)", "v(3)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisen.raw", 0), 
            "file2": ("noisenva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise.m1", "onoise_n1", 1e-60), 
                ("onoise.m1.rd", "onoise_n1_rd", 1e-60), 
                ("onoise.m1.rs", "onoise_n1_rs", 1e-60), 
                ("onoise.m1.id", "onoise_n1_id", 1e-60), 
                ("onoise.m1.1overf", "onoise_n1_flicker", 1e-60), 
            ]
        },
        {	
            "file1": ("tranp.raw", 0, "time"), 
            "file2": ("tranpva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("v(3)", "v(3)", 1e-6, {"tolref": "global"}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global"}), 
            ]
        },
        {	
            "file1": ("acp.raw", 0), 
            "file2": ("acpva.raw", 0), 
            "vectors": [ 
                ("v(3)", "v(3)", 1e-6), 
                ("i(vdd)", "i(vdd)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisep.raw", 0), 
            "file2": ("noisepva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise.m1", "onoise_n1", 1e-60), 
                ("onoise.m1.rd", "onoise_n1_rd", 1e-60), 
                ("onoise.m1.rs", "onoise_n1_rs", 1e-60), 
                ("onoise.m1.id", "onoise_n1_id", 1e-60), 
                ("onoise.m1.1overf", "onoise_n1_flicker", 1e-60), 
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
                ("v(out)", "v(out)", 1e-6, {"tolref": "global"}), 
                ("i(vdd)", "i(vdd)", 1e-12, {"tolref": "global"}), 
            ]
        },
        {	
            # Mostly good match, but some spikes are outside default vntol=1e-6, abstol=1e-12. 
            # Uses global reference for reltol. 
            "file1": ("trannqs.raw", 0, "time"), 
            "file2": ("trannqsva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 1, 
            "vectors": [ 
                ("i(vg1)", "i(vg1)", 1e-15, {"tolref": "global"}), 
                ("i(vg2)", "i(vg2)", 5e-15, {"tolref": "global"}), 
            ]
        },
    ]
}

def b4sd_xlat(dstl):
    # Prepare translator for size dependent parameters structure
    xlat = {}
    for name, data in dstl.cname["b4sd"].items():
        # Get Verilog-A name, set up xlat
        xlat[("sdstruct", name)] = data["vaname"]
    
    return xlat

def customize(dstl, config):
    # Get C functions, transfrom then, and add them
    # to the list of functions that will be dumped in Verilog-A
    for name in [
        "BSIM4NumFingerDiff", 
        "BSIM4PAeffGeo", 
        "BSIM4RdseffGeo", 
        "BSIM4RdsEndIso", 
        "BSIM4RdsEndSha"
    ]:
        ast = astlib.func_def(dstl.data["ast"]["b4geo"], name)
        
        # For BSIM4NumFingerDiff remove casts
        if name=="BSIM4NumFingerDiff":
            for n, p, _ in astlib.Hierarchy(ast).matches(
                lambda node: isinstance(node, c_ast.Cast) 
            ):
                p.replace(n.expr)

        # Dereference arguments in calls to BSIM4NumFingerDiff
        transform.remove_addressof_from_call_arguments(ast, "BSIM4NumFingerDiff", [2, 3, 4, 5])

        # Dereference arguments in calls to BSIM4RdsEndIso
        transform.remove_addressof_from_call_arguments(ast, "BSIM4RdsEndIso", [8])

        # Dereference arguments in calls to BSIM4RdsEndIso
        transform.remove_addressof_from_call_arguments(ast, "BSIM4RdsEndSha", [8])

        dstl.add_funcdef(ast)
    
    # Setup function
    sfunc = astlib.func_def(dstl.data["ast"]["setup"], config["setup_func"])

    # Dereference arguments in calls to BSIM4RdseffGeo
    transform.remove_addressof_from_call_arguments(sfunc, "BSIM4RdseffGeo", [10])
    
    # Remove declaration of noiseAnalGiven and all assignments
    transform.eliminate_declarations(sfunc, "noiseAnalGiven")
    transform.eliminate_assignments(sfunc, "noiseAnalGiven")

    # Assume noiseAnalGiven is 1, eliminate "&& noiseAnalGiven"
    pat = compiler.ccex("_ && noiseAnalGiven")
    for n, p, _ in astlib.Hierarchy(sfunc).matches(
        node=pat, wildcard="_"
    ):
        p.replace(n.left)
    
    # Replace strcmp and strncmp with string comparisons
    pat = compiler.ccex("!strcmp(model->BSIM4version, _)")
    for n, p, _ in astlib.Hierarchy(sfunc).matches(
        node=pat, wildcard="_"
    ):
        lhs = n.expr.args.exprs[0]
        rhs = n.expr.args.exprs[1]
        p.replace(c_ast.BinaryOp("==", lhs, rhs))
    
    # Unfortunately OpenVAF does not support extraction of substrings
    # We simply compare the full string
    pat = compiler.ccex("!strncmp(model->BSIM4version, _, _)")
    for n, p, _ in astlib.Hierarchy(sfunc).matches(
        node=pat, wildcard="_"
    ):
        lhs = n.expr.args.exprs[0]
        rhs = n.expr.args.exprs[1]
        p.replace(c_ast.BinaryOp("==", lhs, rhs))

    # Replace copy(string) with string
    pat = compiler.ccex("copy(_)")
    for n, p, _ in astlib.Hierarchy(sfunc).matches(
        node=pat, wildcard="_"
    ):
        s = n.args.exprs[0]
        p.replace(s)

    # Set createnode_d and createnode_s flags
    # Look for if (createnode!=0) ...
    pat = compiler.ccblk("if (createNode!=0) _; else _;")
    names = [ "createnode_d", "createnode_s" ]
    ndx = 0
    for name, (n, p, _) in zip(names, astlib.Hierarchy(sfunc).matches(
        node=pat, wildcard="_"
    )):
        # Wrap in Compound, add assignment
        p.replace(
            c_ast.Compound([
                n, 
                c_ast.Assignment("=", c_ast.ID(name), c_ast.ID("createNode"))
            ])
        )

    # Temp function
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])

    # Get function BSIM4DioIjthVjmEval
    # Add it to the list of functions that will be dumped in Verilog-A
    ast = astlib.func_def(dstl.data["ast"]["temp"], "BSIM4DioIjthVjmEval")
    dstl.add_funcdef(ast)

    # Dereference arguments in calls to BSIM4RdseffGeo
    transform.remove_addressof_from_call_arguments(tfunc, "BSIM4RdseffGeo", [10])

    # Dereference arguments in calls to BSIM4PAeffGeo
    transform.remove_addressof_from_call_arguments(tfunc, "BSIM4PAeffGeo", [7, 8, 9, 10])

    # Dereference arguments in calls to BSIM4DioIjthVjmEval
    transform.remove_addressof_from_call_arguments(tfunc, "BSIM4DioIjthVjmEval", [4])

    # Change i++ into i=i+1 in first matching for loop
    transform.convert_pp(tfunc, "i")
    
    # Change condition for detecting internal node creation
    pat = compiler.ccex("here->BSIM4sNodePrime != here->BSIM4sNode")
    for n, p, _ in astlib.Hierarchy(tfunc).matches(
        node=pat
    ):
        p.replace(c_ast.ID("createnode_s"))

    pat = compiler.ccex("here->BSIM4dNodePrime != here->BSIM4dNode")
    for n, p, _ in astlib.Hierarchy(tfunc).matches(
        node=pat
    ):
        p.replace(c_ast.ID("createnode_d"))

    # Change niter++ into niter = niter + 1
    transform.convert_pp(tfunc, "niter")
    
    # Change first do-while into while
    n, p, _ = astlib.Hierarchy(tfunc).first(
        lambda node: isinstance(node, c_ast.DoWhile)
    )
    if n is not None:
        p.replace(
            c_ast.While(
                c_ast.BinaryOp("||", 
                    c_ast.BinaryOp("==", c_ast.ID("niter"), c_ast.Constant("int", "0")), 
                    n.cond 
                ), 
                n.stmt
            )
        )

    # Remove declaration of size not found
    transform.eliminate_declarations(tfunc, "Size_Not_Found")

    # Set Size_Not_Found to 1 to remove the if statement
    transform.fold_ifs(tfunc, {
            (None, "Size_Not_Found"): 1,
        }, None
    )

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    
    # Get function BSIM4polyDepletion
    # Add it to the list of functions that will be dumped in Verilog-A
    ast = astlib.func_def(dstl.data["ast"]["load"], "BSIM4polyDepletion")
    dstl.add_funcdef(ast)
    
    # Dereference arguments in calls to BSIM4polyDepletion
    transform.remove_addressof_from_call_arguments(lfunc, "BSIM4polyDepletion", [5, 6])

    # Remove declaration and assignments to ChargeComputationNeeded
    transform.eliminate_declarations(lfunc, "ChargeComputationNeeded")
    transform.eliminate_assignments(lfunc, "ChargeComputationNeeded")

    # Remove assignments to pParam
    transform.eliminate_assignments(lfunc, "pParam")

    # Fold ifs assuming ChargeComputationNeeded is 1
    # ByPass is 0
    transform.fold_ifs(lfunc, {
            (None, "ChargeComputationNeeded"): 1,
            (None, "ByPass"): 0, 
        }, None
    )

    # If there is any ChargeComputationNeeded left, replace it with 1
    for n, p, _ in astlib.Hierarchy(lfunc).matches(
        lambda node: isinstance(node, c_ast.ID) and 
        node.name=="ChargeComputationNeeded"
    ):
        p.replace(c_ast.Constant("int", "1"))

    # Remove code between labels line850 and line860
    # A jump to line850 happens only on bypass. 
    # Immediately before line850 there is a jump to line860. 
    # Therefore this code is dead. 
    transform.remove_between_labels(lfunc, "line850", "line860")
    # Remove jump to line860 (this is now the next line after goto). 
    transform.remove_gotos(lfunc, "line860")

    # Do not remove "goto finished" because it skips a part of code 
    # when xpart<0 (undocumented in bsim_4.8.2 manual)
    # We are going to retarget it a few lines earlier to finished1 
    # so that ddt() will remain unconditional. 
    
    # Retarget goto finished to new target label finished1
    pat = compiler.ccblk("goto finished;")
    for n, p, _ in astlib.Hierarchy(lfunc).matches(
        node=pat
    ):
        n.name = "finished1"
    
    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))

    # print(compiler.dump_c(lfunc))
    # 1/0

    # Replace certain Jacobian terms with 0 or rhs of assignments
    # (conductances obtained via numerical differentiation of capacitors)
    names = set([
        "gcgmgmb", 
        # re.compile("^gcgmdb$"), 
        # re.compile("^gcgmsb$"), 
        "gcgmbb", 
        # re.compile("^gcdgmb$"), 
        "gcsgmb", 
        # re.compile("^gcbgmb$"), 
        # re.compile("^gcggb$"), 
        # re.compile("^gcgdb$"), 
        # re.compile("^gcgsb$"), 
        "gcgbb", 
        # re.compile("^gcdgb$"), 
        "gcsgb", 
        # re.compile("^gcbgb$"), 
        # re.compile("^gcddb$"), 
        # re.compile("^gcdsb$"), 
        "gcsdb", 
        "gcssb", 
        "gcdbb", 
        "gcsbb", 
        # re.compile("^gcbdb$"), 
        # re.compile("^gcbsb$"), 
        # re.compile("^gcdbdb$"), 
        # re.compile("^gcsbsb$"), 
        "gcbbb",
        "gcqbb",  
    ])
    for n1, p1, _ in astlib.Hierarchy(lfunc).matches(
        lambda node: isinstance(node, c_ast.Assignment)
    ):
        for n, p, _ in astlib.Hierarchy(astlib.Placement(n1, "rvalue")).matches(
            lambda node: isinstance(node, c_ast.ID) and 
            node.name in names
        ):
            p.replace(c_ast.Constant("double", "0"))
    # TODO: must remove acnqs because it is not used 
    #       AC delay -(j tau omega) can only be implemented with absdelay()

    # In noise function we have 
    #  Swi = T10 / T11 * here->BSIM3cd * here->BSIM3cd;
    #  T1 = Swi + Ssi;
    # SSi is produced by StrongInversionNoiseEval() and has 
    # a pow(freq, model->BSIM3ef) term in the denominator. 
    # 
    # T11 is proportional to pow(data->freq, model->BSIM3ef)
    # so Swi has a pow(data->freq, model->BSIM3ef) term in 
    # the denominator. 
    # Therefore T1 has a pow(data->freq, model->BSIM3ef) term 
    # in the denominator. 
    # Flicker noise is computed as
    #   (Ssi * Swi) / T1
    # and therefore has pow(data->freq, model->BSIM3ef) term in
    # the denominator. 
    # We remove the pow(data->freq, model->BSIM3ef) term from 
    # StrongInversionNoiseEval() and T11. We compensate by 
    # dividing (m * (SSi * Swi)) / T1 with pow(data->freq, model->BSIM3ef). 
    
    # TODO
    return

    # StrongInversionNoiseEval()
    # Remove EffFreq = pow(freq, model->BSIM3ef); from expressions
    sne = astlib.func_def(dstl.data["ast"]["noise"], "StrongInversionNoiseEval")
    transform.eliminate_declarations(sne, "EffFreq")
    transform.eliminate_assignments(sne, "EffFreq")

    # Remove declaration of pParam and all assignments to pParam
    transform.eliminate_declarations(sne, "pParam")
    transform.eliminate_assignments(sne, "pParam")

    # Replace with x*EffFreq with x in StrongInversionNoiseEval()
    pat = compiler.ccex("_*EffFreq")
    for n1, p1, _ in astlib.Hierarchy(sne).matches(
        node=pat, wildcard="_"
    ):
        p1.replace(n1.left)

    # In noise function 
    nfunc = astlib.func_def(dstl.data["ast"]["noise"], config["noise_func"])

    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(nfunc, compiler.ccex("m"))

    # Remove declaration and assignments to pParam
    transform.eliminate_assignments(nfunc, "pParam")

    # In T11 = ... 
    # replace 
    #   _ * pow(data->freq, model->BSIM3ef) 
    # with
    #   _
    pat = compiler.ccex("T11 = _")
    freqpat = compiler.ccex("_ * pow(data->freq, model->BSIM3ef)")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        for n2, p2, _ in astlib.Hierarchy(p1).matches(node=freqpat, wildcard="_"):
            p2.replace(n2.left)

    # Divide (m * (Ssi * Swi)) / T1 with pow(data->freq, model->BSIM3ef)
    pat = compiler.ccex("(Ssi * Swi) / T1")
    freqpow = compiler.ccex("pow(data->freq, model->BSIM3ef)")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        p1.replace(c_ast.BinaryOp("/", n1, copy.deepcopy(freqpow)))

    # Flicker noise contribuition 
    #   += 0.0 
    # should be
    #   += 0.0 / pow(data->freq, model->BSIM3ef)
    pat = compiler.ccex("_ *= 0.0")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        n1.rvalue = c_ast.BinaryOp("/", c_ast.Constant("double", "0.0"), copy.deepcopy(freqpow))

    # Inline StrongInversionNoiseEval()
    # Inline PSids call
    transform.inline_function(sne, nfunc, 0, "sne_retval")

    # print(compiler.dump_c(nfunc))
    # 1/0

    
def customize_post(dstl, config):
    # Prepare translator for size dependent parameters structure
    xlat = b4sd_xlat(dstl)
    
    # Temp function
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])

    # Noise function
    #nfunc = astlib.func_def(dstl.data["ast"]["noise"], config["noise_func"])

    # Translate size dependent parameters structure references
    var_xlat = { "pParam": "sdstruct" }
    transform.StructRefTranslator(var_xlat, xlat)(tfunc)
    transform.StructRefTranslator(var_xlat, xlat)(lfunc)
    #transform.StructRefTranslator(var_xlat, xlat)(nfunc)
    
    # Translate size dependent parameters structure references in instance getters and setters
    for p in dstl.data["iptab"]:
        # Get script
        if p["gettable"]:
            ckt_var, obj_var, val_var, script = p["script"]
        elif p["settable"]:
            value_var, obj_var, script = p["script"]
        # obj_var->pParam -> pParam
        for n1, p1, _ in astlib.Hierarchy(script).matches(
            lambda node: isinstance(node, c_ast.StructRef) and 
            isinstance(node.name, c_ast.ID) and 
            node.name.name==obj_var and 
            isinstance(node.field, c_ast.ID) and
            node.field.name=="pParam"
        ):
            p1.replace(n1.field)

        # Translate
        transform.StructRefTranslator(var_xlat, xlat)(script)
    
    # Remove empty ifs with i_BSIM3nqsMod for condition
    # They are not removed automatically because condition is not a constant. 
    # vn = dstl.cname["inst"]["BSIM3nqsMod"]["vaname"]
    # for n, p, _ in astlib.Hierarchy(lfunc).matches(
    #     lambda node: isinstance(node, c_ast.If) and 
    #     isinstance(node.cond, c_ast.ID) and 
    #     node.cond.name==vn and 
    #     astlib.branch_empty(node.iftrue) and 
    #     astlib.branch_empty(node.iffalse)
    # ):
    #     p.replace(c_ast.EmptyStatement())
    # transform.compact(lfunc)

    # print(compiler.dump_c(lfunc))
    # 1/0
    