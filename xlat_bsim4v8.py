# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# BSIM3 v4.8.x configuration and conversion

# Correlated noise notes (tnoimod=2)
#
# Current state (SPICE3)
#   Gain from D-S to output: H1
#   Gain from G-S to output: H2
#   Gain from D-S noise source to output: H1
#   Gain from G-S noise source to output: H2*j
#   D-S noise source PSD=4kT*T2*T3
#   G-S noise source PSD=4kT*T2*(omega*sigrat)^2/(1+(omega*sigrat)^2)
#   D-S and G-S sources applied simultaneously 
#   i.e. assuming perfect real correlation
#   Output correlated noise contribution
#     Sout = abs(H1 * sqrt(PSD1)  + H2*j * sqrt(PSD2))^2
#          = 4kT * abs(H1 * T2*T3 + H2*j * T2*(omega*sigrat)^2/(1+(omega*sigrat)^2))^2
# 
# Proposed implementation is similar to PSP, except that there is 
# only one source connected to gate depending on BSIM4mode - G-S or G-D. 
# The proposed implementation is not equal to original BSIM4 because 
#   j*T2*T3*(omega*sigrat)/sqrt(1+(somega*sigrat))
# cannot be implemented with a circuit. 
# If omega << 1/sigrat, the two models (original BSIM4 and the one used here) 
# are equivalent. 
#
# Implementation: generate two signals at the same time
#   Signal 1: sqrt(abs(4kt*T2*T3))
#   Signal 2: sqrt(abs(4kt*T2))*(j*omega*sigrat)/(1+j*omega*sigrat))
#
# 1. Generate current signal i=1 flowing out of node N
# 2. Parallel RC, R=1, C=sigrat
#    Branch current of current source flowing out of N: i
#    Node voltage at N: - i/(1 + j omega sigrat)
#    Capacitor current flowing from N: ic = - j omega sigrat / (1 + j omega sigrat)
# 3. Controlled current source D-S: sqrt(4kT*T2*T3) * i
# 4. Controlled current source G-S: - sqrt(4kT*T2) * ic
#
# For BSIM4mode<0 controlled sources drive S-D, G-D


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
    # Irrelevant variant flags
    "irrelevant_variant_flags": set([
        "simplified_noise", 
        "outvars_intnodes"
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
		"noise":  "bsim4/b4noi.c", 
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
            # ( "(!ckt->CKTcurJob) || (ckt->CKTcurJob->JOBtype < 9);", "1;" ), 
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
            # For BSIM4trnqsMod or BSIM4acnqsMod the NIintegrate() is called conditionally. 
            # Make it unconditional. 
            # Handle initialization of BSIM4qcheq because ddt() is always applied. 
            # Use a simpler condition (ignore BSIM4acnqsmod) because we implement 
            # only the time-domain NQS model. 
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

Instance parameters acnqsmod, trnqsmod, rbodymod, rgatemod, geomod, 
rgeomod, cgso, cgdo, cgbo, xgw, ngcon, rbdb, rbsb, rbpb, rbps, rbpd, 
and min were prefixed with instance_ (i.e. nqsmod was renamed to 
instance_nqsmod). 

Parameters ic, icvds, icvgs, and icvbs were removed. Initial conditions 
should be set via the simulator's initial conditions mechanism. 

Parameters acnqsmod and instance_acnqsmod have the same effect as 
trnqsmod and instance_trnqsmod. Verilog-A does not provide frequency 
domain modelling for ac analysis. The NQS model always uses the lumped 
approximation. 

The BSIM4 AC NQS model is independent of the transient NQS model. 
Unfortunately it is not consistent with the transient NQS model. 
In this Verilog-A implementation the original AC NQS model is not 
available. In AC analysis the linearized version of the trnqs model is used. 

When used with Ngspice, compile the module with __NGSPICE__ defined. 
This will rename the gare resistor noise for rgratemod=3 from rg into rg3. 
This is neccessary because the gate resistor noise for rgatemod=3 
contributes to a different branch than for rgatemod<3. Due to different 
references these two noise sources cannot be merged into one by 
VADistiller. Unfortunately Ngspice also does not know how to merge 
multiple noise sources with the same name into a single contribution. 
Therefore the only solution is to rename one of the two rg contributions. 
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
        "charge": "q_int", 
        "noise_int": "noise_int", 
    }, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": {}, 
    # Grafted internal nodes, a set with entries of the form
    # (Verilog-A node name, node field name)
    "graft_internals": {
        ( "noise_int", "BSIM4noiseNode" ), 
    },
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
			# BSIM4type was removed when we ignored nmos and pmos parameters
			("int", "BSIM4type"), 
		], 
        "temp": [
            ("int", ("createnode_d", 0)), 
            ("int", ("createnode_s", 0)), 
        ], 
        "noise": [
            # Set use counter to 1 because these variables are used only in verbatim blocks
            ("double", ("efn_retval", 0), None, None, None, 1), # Return value from Eval1ovFNoise
            ("double", ("tn2dspsd", 0), None, None, None, 1), # D-S correlated noise PSD factor
            ("double", ("tn2gspsd", 0), None, None, None, 1), # G-S correlated noise PSD factor
            ("double", ("tn2sigrat", 0), None, None, None, 1), # G-S correlated noise time constant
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
        ], 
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
            "outvar": False, 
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
[#state,BSIM4vgs#]  = [#mod,BSIM4type#] * $limit(V(g_int, s_int), DEVlimitOldGet);
[#state,BSIM4vds#]  = [#mod,BSIM4type#] * $limit(V(d_int, s_int), DEVlimitOldGet);
[#state,BSIM4vbs#]  = [#mod,BSIM4type#] * $limit(V(b_int, s_int), DEVlimitOldGet);
[#state,BSIM4vges#] = [#mod,BSIM4type#] * $limit(V(g, s_int), DEVlimitOldGet);
[#state,BSIM4vgms#] = [#mod,BSIM4type#] * $limit(V(gmid_int, s_int), DEVlimitOldGet);
[#state,BSIM4vdbs#] = [#mod,BSIM4type#] * $limit(V(db_int, s_int), DEVlimitOldGet);
[#state,BSIM4vsbs#] = [#mod,BSIM4type#] * $limit(V(sb_int, s_int), DEVlimitOldGet);
[#state,BSIM4vses#] = [#mod,BSIM4type#] * $limit(V(s, s_int), DEVlimitOldGet);
[#state,BSIM4vdes#] = [#mod,BSIM4type#] * $limit(V(d, s_int), DEVlimitOldGet);

/* Previous values computed from stored previous values */
[#state,BSIM4vbd#]  = [#state,BSIM4vbs#]  - [#state,BSIM4vds#];
[#state,BSIM4vdbd#] = [#state,BSIM4vdbs#] - [#state,BSIM4vds#];
[#load,0,vgdo#]     = [#state,BSIM4vgs#]  - [#state,BSIM4vds#];
[#load,0,vgedo#]    = [#state,BSIM4vges#] - [#state,BSIM4vds#];
[#load,0,vgmdo#]    = [#state,BSIM4vgms#] - [#state,BSIM4vds#];
[#load,0,vsbdo#]    = [#state,BSIM4vsbs#] - [#state,BSIM4vds#];

if ([#mod,BSIM4mtrlMod#]) begin
    [#load,0,toxe#] = [#mod,BSIM4eot#];
end else begin
    [#load,0,toxe#] = [#mod,BSIM4toxe#];
end

[#inst,BSIM4von#] = [#mod,BSIM4type#] * [#inst,BSIM4vth0#] + (
    - [#b4sd,BSIM4k1#] * [#b4sd,BSIM4sqrtPhi#] * sqrt(1.0 + [#b4sd,BSIM4lpeb#] / [#b4sd,BSIM4leff#])
    + [#b4sd,BSIM4k3#] * [#load,0,toxe#] * [#b4sd,BSIM4phi#] / ( [#b4sd,BSIM4weff#] + [#b4sd,BSIM4w0#] )
);
        """, 
        # Stores the new state for limiting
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
[#load,0,vses#] = [#mod,BSIM4type#] * $limit(V(s, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vses#], [#load,0,limited#]);
[#load,0,vdes#] = [#mod,BSIM4type#] * $limit(V(d, s_int), DEVlimitNewSet, [#mod,BSIM4type#] * [#load,0,vdes#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_NOISE_CALC": """
[#noise,0,tn2dspsd#] = 4 * VACONSTboltz * $temperature * [#noise,0,T2#] * [#noise,0,T3#];
[#noise,0,tn2gspsd#] = 4 * VACONSTboltz * $temperature * [#noise,0,T2#];
[#noise,0,tn2sigrat#] = [#noise,0,sigrat#];
""", 
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "BSIM4setup" ), 
        ( "temp", "BSIM4temp" ), 
        ( "load", "BSIM4load" ), 
        ( "noise", "BSIM4noise" ), 
    ], 
    # Do not dump automatically generated residuals (contributions)
    "skip_residuals": True, 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {
        # Add contributions manually... the C source is a hard-to-sort-out mess
        ( "load", "BSIM4load" ): """
I(d_int) <+ -[#load,0,mult_i#] * ( 
      [#load,0,ceqjd#] 
    - [#load,0,ceqbd#] 
    - [#load,0,ceqdrn#] 
    + [#load,0,Idtoteq#]
) + [#load,0,mult_q#] * [#load,0,ceqqd#];
I(g_int) <+ (
      [#load,0,mult_q#] * [#load,0,ceqqg#] 
    + [#load,0,mult_i#] * [#load,0,Igtoteq#]
);

// Substrate resistance network
if (![#inst,BSIM4rbodyMod#]) begin
    // Disabled substrate resistance network
    // Diodes b_int-s_int and b_int-d_int
    I(b_int) <+ -[#load,0,mult_i#] * ( 
          [#load,0,ceqbd#] 
        + [#load,0,ceqbs#] 
        - [#load,0,ceqjd#] 
        - [#load,0,ceqjs#] 
        + [#load,0,Ibtoteq#] 
    ) + [#load,0,mult_q#] * [#load,0,ceqqb#] ;
    I(s_int) <+ -[#load,0,mult_i#] * ( 
          [#load,0,ceqdrn#] 
        - [#load,0,ceqbs#] 
        + [#load,0,ceqjs#] 
        + [#load,0,Istoteq#]
    ) - [#load,0,mult_q#] * (
        + [#load,0,ceqqg#] 
        + [#load,0,ceqqb#] 
        + [#load,0,ceqqd#]
        + [#load,0,ceqqgmid#] 
    );
end else begin
    // Enabled substrate resistance network
    // Nonlinear/capacitive part
    // Diodes sb_int-s_int and sb_int-s_int
    // Capacitive current flowing towards d_int/s_int is ceqqjd/ceqqjs 
    I(db_int) <+ [#load,0,mult_i#] * [#load,0,ceqjd#] + [#load,0,mult_q#] * [#load,0,ceqqjd#]; 
    I(b_int) <+ -[#load,0,mult_i#] * ( 
          [#load,0,ceqbd#] 
        + [#load,0,ceqbs#] 
        + [#load,0,Ibtoteq#] 
    ) + [#load,0,mult_q#] * [#load,0,ceqqb#];
    I(sb_int) <+ [#load,0,mult_i#] * [#load,0,ceqjs#] + [#load,0,mult_q#] * [#load,0,ceqqjs#];
    I(s_int) <+ -[#load,0,mult_i#] * ( 
          [#load,0,ceqdrn#] 
        - [#load,0,ceqbs#] 
        + [#load,0,ceqjs#] 
        + [#load,0,Istoteq#]
    ) - [#load,0,mult_q#] * (
          [#load,0,ceqqd#] 
        + [#load,0,ceqqg#] 
        + [#load,0,ceqqb#] 
        + [#load,0,ceqqjd#] // qs = -(qg+qd+qb), ceqqd is ddt(qd-qbd), ceqqjd=ddt(qbd)
                            // therefore ddt(qd)=ceqqd+ceqqjd
        + [#load,0,ceqqjs#] // ceqjs=ddt(qbs) flows into s_int, we must add it here
        + [#load,0,ceqqgmid#] 
    );

    // Linear resistive part
    I(b, db_int) <+ [#load,0,mult_i#] * [#inst,BSIM4grbdb#] * V(b, db_int);
    I(b, b_int) <+ [#load,0,mult_i#] * [#inst,BSIM4grbpb#] * V(b, b_int);
    I(b_int, db_int) <+ [#load,0,mult_i#] * [#inst,BSIM4grbpd#] * V(b_int, db_int);
    I(b_int, sb_int) <+ [#load,0,mult_i#] * [#inst,BSIM4grbps#] * V(b_int, sb_int);
    I(b, sb_int) <+ [#load,0,mult_i#] * [#inst,BSIM4grbsb#] * V(b, sb_int);
end

// Gate series resistance 
// It was eliminated during nonlinear term processing. 
if ([#inst,BSIM4rgateMod#]==1) begin
    // geltd is the conductance of Rgeltd
    I(g, g_int) <+ [#load,0,mult_i#] * [#load,0,geltd#] * V(g, g_int);
end else if ([#inst,BSIM4rgateMod#]==2) begin
    // BSIM4gcrg is the conductance of Rgeltd and Rii in series
    I(g, g_int) <+ [#load,0,mult_i#] * [#inst,BSIM4gcrg#] * V(g, g_int);
end else if ([#inst,BSIM4rgateMod#]==3) begin
    // geltd is the conductance of Rgeltd
    I(g, gmid_int) <+ [#load,0,mult_i#] * [#load,0,geltd#] * V(g, gmid_int);
    // BSIM4gcrg is the conductance of Rii
    I(gmid_int, g_int) <+ [#load,0,mult_i#] * [#inst,BSIM4gcrg#] * V(gmid_int, g_int);
    // Capacitors connected to gmid
    I(gmid_int) <+ [#load,0,mult_q#] * [#load,0,ceqqgmid#];
end

// Series resistance of D/S
if (![#mod,BSIM4rdsMod#]) begin
    // Internal Rds model (rdsmod=0)
    // Voltage-dependent Rds is symmetric wrt. D/S and accounted for in Ids characteristic
    // Drain series resistance Rddiff
    I(d, d_int) <+ [#load,0,mult_i#] * [#load,0,gdpr#] * V(d, d_int);
    // Source series resistance Rsdiff
    I(s, s_int) <+ [#load,0,mult_i#] * [#load,0,gspr#] * V(s, s_int);
end else begin
    // External Rd/Rs model (included in series resistances of D/S)
    // Rd and Rs are voltage dependent 
    // Drain series resistance: Rddiff + Rd(V)
    // Source series resistance: Rsdiff + Rs(V)
    I(d, d_int) <+ [#load,0,mult_i#] * [#inst,BSIM4gdtot#] * V(d, d_int);
    I(s, s_int) <+ [#load,0,mult_i#] * [#inst,BSIM4gstot#] * V(s, s_int);
end

// NQS model
if ([#inst,BSIM4trnqsMod#]) begin
    // Internal charge node, input is unscaled charge, output is unscaled delayed charge
    I(q_int) <+ -(cqcheq-cqdef) + [#inst,BSIM4gtau#] * V(q_int);
    // Contributions to d_int, g_int, and s_int, scaled with mult_q
    I(d_int) <+ [#load,0,mult_q#] * [#load,0,dxpart#] * [#inst,BSIM4gtau#] * V(q_int);
    I(s_int) <+ [#load,0,mult_q#] * [#load,0,sxpart#] * [#inst,BSIM4gtau#] * V(q_int);
    I(g_int) <+ - [#load,0,mult_q#] * [#inst,BSIM4gtau#] * V(q_int);
end
""", 
        # Branches for correlated noise model
        ( "module", None ): """
branch (noise_int) noise_br_i;
branch (noise_int) noise_br_r;
branch (noise_int) noise_br_c;
""", 
        # Collapse noise_int node if BSIM4tnoiMod!=2
        # Make acnqsmod use the same model as trnqsmod does
        ( "setup", "BSIM4setup" ): """
if ([#mod,BSIM4tnoiMod#]!=2) begin
    V(noise_int) <+ 0;
end
[#inst,BSIM4trnqsMod#] = [#inst,BSIM4trnqsMod#] || [#inst,BSIM4acnqsMod#];
""", 
        # Correlated noise model
        ( "noise", "BSIM4noise" ): """
// Correlated D-S, G-S noise subcircuit
I(noise_br_r) <+ V(noise_int);
I(noise_br_c) <+ ddt([#noise,0,tn2sigrat#]*V(noise_int));
if ([#mod,BSIM4tnoiMod#]==2) begin
    I(noise_br_i) <+ white_noise(1, "corl");
    if ([#inst,BSIM4mode#]>=0) begin
        I(d_int, s_int) <+   sqrt([#noise,0,tn2dspsd#]) * I(noise_br_i);
        I(g_int, s_int) <+ - sqrt([#noise,0,tn2gspsd#]) * I(noise_br_c);
    end else begin
        I(s_int, d_int) <+   sqrt([#noise,0,tn2dspsd#]) * I(noise_br_i);
        I(g_int, d_int) <+ - sqrt([#noise,0,tn2gspsd#]) * I(noise_br_c);
    end
end
"""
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
    ], 
    # After Jacobian term classification is done some terms are marked as 
    # linear and some as nonlinear. These terms will be reclassified as 
    # nonlinear regardless of how they were classified by the converter. 
    "nonlinear_jacobian_terms": [
        ("inst", "BSIM4gtau"), 
        
        ("inst", "BSIM4gbs"), 
        ("inst", "BSIM4gbd"), 
        
        ("load", "FwdSum", 0), 
        ("load", "RevSum", 0), 

        # # Definitely nonlinear, T1*term, where T1 is qdef*... 
        # # and qdef is the NQS charge node voltage 
        ("load", "ddxpart_dVb", 0), 
        ("load", "ddxpart_dVd", 0), 
        ("load", "ddxpart_dVs", 0), 
        ("load", "ddxpart_dVg", 0), 

        ("load", "dsxpart_dVb", 0), 
        ("load", "dsxpart_dVd", 0), 
        ("load", "dsxpart_dVg", 0), 
        ("load", "dsxpart_dVs", 0), 

        ("load", "gbbdp", 0), 
        ("load", "gbbsp", 0), 
        ("load", "gbdpb", 0), 
        ("load", "gbdpdp", 0), 
        ("load", "gbdpg", 0), 
        ("load", "gbdpsp", 0), 
        ("load", "gbspb", 0), 
        ("load", "gbspdp", 0), 
        ("load", "gbspg", 0), 
        ("load", "gbspsp", 0), 

        ("load", "gIbtotb", 0), 
        ("load", "gIbtotd", 0), 
        ("load", "gIbtotg", 0), 
        ("load", "gIbtots", 0), 
        ("load", "gIdtotb", 0), 
        ("load", "gIdtotd", 0), 
        ("load", "gIdtotg", 0), 
        ("load", "gIdtots", 0), 
        ("load", "gIgtotb", 0), 
        ("load", "gIgtotd", 0), 
        ("load", "gIgtotg", 0), 
        ("load", "gIgtots", 0), 
        ("load", "gIstotb", 0), 
        ("load", "gIstotd", 0), 
        ("load", "gIstots", 0), 
        ("load", "gdtot", 0), 
        ("load", "gdtotb", 0), 
        ("load", "gdtotd", 0), 
        ("load", "gdtotg", 0), 
        ("load", "gdtots", 0), 
        ("load", "ggidlb", 0), 
        ("load", "ggidld", 0), 
        ("load", "ggidlg", 0), 
        ("load", "ggislb", 0), 
        ("load", "ggislg", 0), 
        ("load", "ggisls", 0), 
        ("load", "gjbd", 0), 
        ("load", "gjbs", 0), 
        ("load", "gstot", 0), 
        ("load", "gstotb", 0), 
        ("load", "gstotd", 0), 
        ("load", "gstotg", 0), 
        ("load", "gstots", 0), 
    ], 
    "forced_removal_nonlinear_terms": [
        # These terms occur in equivalent current formulae
        # They were added manually (they do not occur in the Jacobian load expressions)
        # ceqbd
        ("inst", "BSIM4gbds"), 
        ("inst", "BSIM4ggidld"), 
        ("inst", "BSIM4gbgs"), 
        ("inst", "BSIM4ggidlg"), 
        ("inst", "BSIM4gbbs"), 
        ("inst", "BSIM4ggidlb"), 

        # ceqbs
        ("inst", "BSIM4gbds"), 
        ("inst", "BSIM4ggisls"), 
        ("inst", "BSIM4gbgs"), 
        ("inst", "BSIM4ggislg"), 
        ("inst", "BSIM4gbbs"), 
        ("inst", "BSIM4ggislb"), 

        # Idtoteq
        ("inst", "BSIM4gIgdg"), 
        ("inst", "BSIM4gIgcsd"), 
        ("inst", "BSIM4gIgcsb"), 
        ("inst", "BSIM4gIgcdg"), 
        ("inst", "BSIM4gIgcdd"), 
        ("inst", "BSIM4gIgcdb"), 
        ("inst", "BSIM4gIgcsg"), 
        
        # Ibtoteq
        ("inst", "BSIM4gIgbg"), 
        ("inst", "BSIM4gIgbd"), 
        ("inst", "BSIM4gIgbb"), 

        # Istoteq
        ("inst", "BSIM4gIgsg"), 
        ("load", "gIstotg", 0), 

        
    ], 
    # Assignments to these variables should not be processed for nonlinear Jacobian term removal
    "exclude_assignments" : [
        # Residual processing removes the BSIM4gbs/BSIM4gbd term
        # which equals CKTgmin. Should not do that. 
        # BSIM4cbs/BSIM4cbd is not an equivalent current anyway. 
        ("inst", "BSIM4cbs"), 
        ("inst", "BSIM4cbd"), 
    ], 
    # Noise source renaming
    # Need to do this because the third rg source cannot be merged with the first two 
    # due to different branch where it contributes. Ngspice does not know how to 
    # merge noise sources with the same name into a single contribution. 
    # Therefore we rename the rg noise source into rg3 when rgatemod=3. 
    # The rg noise source contributes 0 if rgatemod=3. 
    "rename_noise": {
        # Reference function, node1, node2 or None, source name : new name, macro for conditional renaming
        ( "I", "gmid_int", "g", "rg" ): ( "rg3", "__NGSPICE__" ), 
    }, 
    # Noise source merging (name, type)
    # Type can be either flicker or white. 
    "merge_noise": {
        "rg": "white", 
        "rbps": "white", 
        "rbpd": "white", 
        "rbpb": "white", 
        "id": "white", 
        "igs": "white", 
        "igd": "white", 
        "flicker": "flicker", 
    },
}

validation = {
    "forceplot": False, 
    "files": {
        "models.inc": """
            // NMOS model, BSIM4 4.8.3
            .model n1 nmos level=54 version=4.8.3 
            + binunit=(1) paramchk=(1) mobmod=(0) 
            + capmod=(2) igcmod=(1) igbmod=(1) geomod=(1) diomod=(1) rdsmod=(0) 
            + rbodymod=(1) rgatemod=(1) permod=(1) acnqsmod=(0) trnqsmod=(0) 
            + tnom=(27) toxe=(1.85e-9) toxp=(1.2e-9) toxm=(1.85e-9) dtox=(0.65e-9) 
            + epsrox=(3.9) wint=(5e-009) lint=(5.25e-009) ll=(0) wl=(0) lln=(1) 
            + wln=(1) lw=(0) ww=(0) lwn=(1) wwn=(1) lwl=(0) wwl=(0) xpart=(0) 
            + toxref=(1.85e-9) xl=(-30e-9) vth0=(0.423) k1=(0.4) k2=(0.01) k3=(0) 
            + k3b=(0) w0=(2.5e-006) dvt0=(1) dvt1=(2) dvt2=(-0.032) dvt0w=(0) 
            + dvt1w=(0) dvt2w=(0) dsub=(0.1) minv=(0.05) voffl=(0) 
            + dvtp0=(1.0e-009) dvtp1=(0.1) lpe0=(0) lpeb=(0) xj=(1.96e-008) 
            + ngate=(2e+020) ndep=(2.54e+018) nsd=(2e+020) phin=(0) cdsc=(0.000) 
            + cdscb=(0) cdscd=(0) cit=(0) voff=(-0.13) nfactor=(1.9) eta0=(0.0058) 
            + etab=(0) vfb=(-0.55) u0=(0.0491) ua=(6e-010) ub=(1.2e-018) uc=(0) 
            + vsat=(124340) a0=(1.0) ags=(1e-020) a1=(0) a2=(1.0) b0=(0) b1=(0) 
            + keta=(0.04) dwg=(0) dwb=(0) pclm=(0.04) pdiblc1=(0.001) 
            + pdiblc2=(0.001) pdiblcb=(-0.005) drout=(0.5) pvag=(1e-020) 
            + delta=(0.01) pscbe1=(8.14e+008) pscbe2=(1e-007) fprout=(0.2) 
            + pdits=(0.08) pditsd=(0.23) pditsl=(2.3e+006) rsh=(5) rdsw=(165) 
            + rsw=(85) rdw=(85) rdswmin=(0) rdwmin=(0) rswmin=(0) prwg=(0) 
            + prwb=(6.8e-011) wr=(1) alpha0=(0.074) alpha1=(0.005) beta0=(30) 
            + agidl=(0.0002) bgidl=(2.1e+009) cgidl=(0.0002) egidl=(0.8) 
            + aigbacc=(0.012) bigbacc=(0.0028) cigbacc=(0.002) nigbacc=(1) 
            + aigbinv=(0.014) bigbinv=(0.004) cigbinv=(0.004) eigbinv=(1.1) 
            + nigbinv=(3) aigc=(0.012) bigc=(0.0028) cigc=(0.002) aigsd=(0.012) 
            + bigsd=(0.0028) cigsd=(0.002) nigc=(1) poxedge=(1) pigcd=(1) ntox=(1) 
            + xrcrg1=(12) xrcrg2=(5) cgso=(1.5e-010) cgdo=(1.5e-010) 
            + cgbo=(2.56e-011) cgdl=(2.653e-10) cgsl=(2.653e-10) ckappas=(0.03) 
            + ckappad=(0.03) acde=(1) moin=(15) noff=(0.9) voffcv=(0.02) 
            + kt1=(-0.11) kt1l=(0) kt2=(0.022) ute=(-1.5) ua1=(4.31e-009) 
            + ub1=(7.61e-018) uc1=(-5.6e-011) prt=(0) at=(33000) fnoimod=(1) 
            + tnoimod=(0) jss=(0.0001) jsws=(1e-011) jswgs=(1e-010) njs=(1) 
            + ijthsfwd=(0.01) ijthsrev=(0.001) bvs=(10) xjbvs=(1) jsd=(0.0001) 
            + jswd=(1e-011) jswgd=(1e-010) njd=(1) ijthdfwd=(0.01) ijthdrev=(0.001) 
            + bvd=(10) xjbvd=(1) pbs=(1) cjs=(0.0005) mjs=(0.5) pbsws=(1) 
            + cjsws=(5e-010) mjsws=(0.33) pbswgs=(1) cjswgs=(3e-010) mjswgs=(0.33) 
            + pbd=(1) cjd=(0.0005) mjd=(0.5) pbswd=(1) cjswd=(5e-010) mjswd=(0.33) 
            + pbswgd=(1) cjswgd=(5e-010) mjswgd=(0.33) tpb=(0.005) tcj=(0.001) 
            + tpbsw=(0.005) tcjsw=(0.001) tpbswg=(0.005) tcjswg=(0.001) xtis=(3) 
            + xtid=(3) dmcg=(0e-006) dmci=(0e-006) dmdg=(0e-006) dmcgt=(0e-007) 
            + dwj=(0.0e-008) xgw=(0e-007) xgl=(0e-008) rshg=(0.4) gbmin=(1e-010) 
            + rbpb=(5) rbpd=(15) rbps=(15) rbdb=(15) rbsb=(15) ngcon=(1)

            // PMOS model, BSIM4 4.8.3
            .model p1 pmos level=54 version=4.8.3 
            + binunit=(1) paramchk=(1) mobmod=(0) capmod=(2) igcmod=(1) 
            + igbmod=(1) geomod=(1) diomod=(1) rdsmod=(0) rbodymod=(1) 
            + rgatemod=(1) permod=(1) acnqsmod=(0) trnqsmod=(0) tnom=(27) 
            + toxe=(1.95e-009) toxp=(1.2e-009) toxm=(1.95e-009) dtox=(0.75e-9) 
            + epsrox=(3.9) wint=(5e-009) lint=(5.25e-009) ll=(0) wl=(0) lln=(1) 
            + wln=(1) lw=(0) ww=(0) lwn=(1) wwn=(1) lwl=(0) wwl=(0) xpart=(0) 
            + toxref=(1.95e-009) xl=(-30e-9) vth0=(-0.365) k1=(0.4) k2=(-0.01) 
            + k3=(0) k3b=(0) w0=(2.5e-006) dvt0=(1) dvt1=(2) dvt2=(-0.032) 
            + dvt0w=(0) dvt1w=(0) dvt2w=(0) dsub=(0.1) minv=(0.05) voffl=(0) 
            + dvtp0=(1e-009) dvtp1=(0.05) lpe0=(0) lpeb=(0) xj=(1.96e-008) 
            + ngate=(2e+020) ndep=(1.87e+018) nsd=(2e+020) phin=(0) cdsc=(0.000) 
            + cdscb=(0) cdscd=(0) cit=(0) voff=(-0.126) nfactor=(1.9) 
            + eta0=(0.0058) etab=(0) vfb=(0.55) u0=(0.00574) ua=(2.0e-009) 
            + ub=(0.5e-018) uc=(0) vsat=(70000) a0=(1.0) ags=(1e-020) a1=(0) 
            + a2=(1) b0=(-1e-020) b1=(0) keta=(-0.047) dwg=(0) dwb=(0) 
            + pclm=(0.12) pdiblc1=(0.001) pdiblc2=(0.001) pdiblcb=(3.4e-008) 
            + drout=(0.56) pvag=(1e-020) delta=(0.01) pscbe1=(8.14e+008) 
            + pscbe2=(9.58e-007) fprout=(0.2) pdits=(0.08) pditsd=(0.23) 
            + pditsl=(2.3e+006) rsh=(5) rdsw=(165) rsw=(85) rdw=(85) rdswmin=(0) 
            + rdwmin=(0) rswmin=(0) prwg=(3.22e-008) prwb=(6.8e-011) wr=(1) 
            + alpha0=(0.074) alpha1=(0.005) beta0=(30) agidl=(0.0002) 
            + bgidl=(2.1e+009) cgidl=(0.0002) egidl=(0.8) aigbacc=(0.012) 
            + bigbacc=(0.0028) cigbacc=(0.002) nigbacc=(1) aigbinv=(0.014) 
            + bigbinv=(0.004) cigbinv=(0.004) eigbinv=(1.1) nigbinv=(3) aigc=(0.69) 
            + bigc=(0.0012) cigc=(0.0008) aigsd=(0.0087) bigsd=(0.0012) 
            + cigsd=(0.0008) nigc=(1) poxedge=(1) pigcd=(1) ntox=(1) xrcrg1=(12) 
            + xrcrg2=(5) cgso=(1.5e-010) cgdo=(1.5e-010) cgbo=(2.56e-011) 
            + cgdl=(2.653e-10) cgsl=(2.653e-10) ckappas=(0.03) ckappad=(0.03) 
            + acde=(1) moin=(15) noff=(0.9) voffcv=(0.02) kt1=(-0.11) kt1l=(0) 
            + kt2=(0.022) ute=(-1.5) ua1=(4.31e-009) ub1=(7.61e-018) uc1=(-5.6e-011) 
            + prt=(0) at=(33000) fnoimod=(1) tnoimod=(0) jss=(0.0001) jsws=(1e-011) 
            + jswgs=(1e-010) njs=(1) ijthsfwd=(0.01) ijthsrev=(0.001) bvs=(10) 
            + xjbvs=(1) jsd=(0.0001) jswd=(1e-011) jswgd=(1e-010) njd=(1) 
            + ijthdfwd=(0.01) ijthdrev=(0.001) bvd=(10) xjbvd=(1) pbs=(1) 
            + cjs=(0.0005) mjs=(0.5) pbsws=(1) cjsws=(5e-010) mjsws=(0.33) 
            + pbswgs=(1) cjswgs=(3e-010) mjswgs=(0.33) pbd=(1) cjd=(0.0005) 
            + mjd=(0.5) pbswd=(1) cjswd=(5e-010) mjswd=(0.33) pbswgd=(1) 
            + cjswgd=(5e-010) mjswgd=(0.33) tpb=(0.005) tcj=(0.001) tpbsw=(0.005) 
            + tcjsw=(0.001) tpbswg=(0.005) tcjswg=(0.001) xtis=(3) xtid=(3) 
            + dmcg=(0e-006) dmci=(0e-006) dmdg=(0e-006) dmcgt=(0e-007) 
            + dwj=(0.0e-008) xgw=(0e-007) xgl=(0e-008) rshg=(0.4) gbmin=(1e-010) 
            + rbpb=(5) rbpd=(15) rbps=(15) rbdb=(15) rbsb=(15) ngcon=(1)
        """, 
        "modelsva.inc": """
            // NMOS model, BSIM4 4.8.3
            .model n1 sp_bsim4v8 type=1 version=4.8.3
            + binunit=(1) paramchk=(1) mobmod=(0) 
            + capmod=(2) igcmod=(1) igbmod=(1) geomod=(1) diomod=(1) rdsmod=(0) 
            + rbodymod=(1) rgatemod=(1) permod=(1) acnqsmod=(0) trnqsmod=(0) 
            + tnom=(27) toxe=(1.85e-9) toxp=(1.2e-9) toxm=(1.85e-9) dtox=(0.65e-9) 
            + epsrox=(3.9) wint=(5e-009) lint=(5.25e-009) ll=(0) wl=(0) lln=(1) 
            + wln=(1) lw=(0) ww=(0) lwn=(1) wwn=(1) lwl=(0) wwl=(0) xpart=(0) 
            + toxref=(1.85e-9) xl=(-30e-9) vth0=(0.423) k1=(0.4) k2=(0.01) k3=(0) 
            + k3b=(0) w0=(2.5e-006) dvt0=(1) dvt1=(2) dvt2=(-0.032) dvt0w=(0) 
            + dvt1w=(0) dvt2w=(0) dsub=(0.1) minv=(0.05) voffl=(0) 
            + dvtp0=(1.0e-009) dvtp1=(0.1) lpe0=(0) lpeb=(0) xj=(1.96e-008) 
            + ngate=(2e+020) ndep=(2.54e+018) nsd=(2e+020) phin=(0) cdsc=(0.000) 
            + cdscb=(0) cdscd=(0) cit=(0) voff=(-0.13) nfactor=(1.9) eta0=(0.0058) 
            + etab=(0) vfb=(-0.55) u0=(0.0491) ua=(6e-010) ub=(1.2e-018) uc=(0) 
            + vsat=(124340) a0=(1.0) ags=(1e-020) a1=(0) a2=(1.0) b0=(0) b1=(0) 
            + keta=(0.04) dwg=(0) dwb=(0) pclm=(0.04) pdiblc1=(0.001) 
            + pdiblc2=(0.001) pdiblcb=(-0.005) drout=(0.5) pvag=(1e-020) 
            + delta=(0.01) pscbe1=(8.14e+008) pscbe2=(1e-007) fprout=(0.2) 
            + pdits=(0.08) pditsd=(0.23) pditsl=(2.3e+006) rsh=(5) rdsw=(165) 
            + rsw=(85) rdw=(85) rdswmin=(0) rdwmin=(0) rswmin=(0) prwg=(0) 
            + prwb=(6.8e-011) wr=(1) alpha0=(0.074) alpha1=(0.005) beta0=(30) 
            + agidl=(0.0002) bgidl=(2.1e+009) cgidl=(0.0002) egidl=(0.8) 
            + aigbacc=(0.012) bigbacc=(0.0028) cigbacc=(0.002) nigbacc=(1) 
            + aigbinv=(0.014) bigbinv=(0.004) cigbinv=(0.004) eigbinv=(1.1) 
            + nigbinv=(3) aigc=(0.012) bigc=(0.0028) cigc=(0.002) aigsd=(0.012) 
            + bigsd=(0.0028) cigsd=(0.002) nigc=(1) poxedge=(1) pigcd=(1) ntox=(1) 
            + xrcrg1=(12) xrcrg2=(5) cgso=(1.5e-010) cgdo=(1.5e-010) 
            + cgbo=(2.56e-011) cgdl=(2.653e-10) cgsl=(2.653e-10) ckappas=(0.03) 
            + ckappad=(0.03) acde=(1) moin=(15) noff=(0.9) voffcv=(0.02) 
            + kt1=(-0.11) kt1l=(0) kt2=(0.022) ute=(-1.5) ua1=(4.31e-009) 
            + ub1=(7.61e-018) uc1=(-5.6e-011) prt=(0) at=(33000) fnoimod=(1) 
            + tnoimod=(0) jss=(0.0001) jsws=(1e-011) jswgs=(1e-010) njs=(1) 
            + ijthsfwd=(0.01) ijthsrev=(0.001) bvs=(10) xjbvs=(1) jsd=(0.0001) 
            + jswd=(1e-011) jswgd=(1e-010) njd=(1) ijthdfwd=(0.01) ijthdrev=(0.001) 
            + bvd=(10) xjbvd=(1) pbs=(1) cjs=(0.0005) mjs=(0.5) pbsws=(1) 
            + cjsws=(5e-010) mjsws=(0.33) pbswgs=(1) cjswgs=(3e-010) mjswgs=(0.33) 
            + pbd=(1) cjd=(0.0005) mjd=(0.5) pbswd=(1) cjswd=(5e-010) mjswd=(0.33) 
            + pbswgd=(1) cjswgd=(5e-010) mjswgd=(0.33) tpb=(0.005) tcj=(0.001) 
            + tpbsw=(0.005) tcjsw=(0.001) tpbswg=(0.005) tcjswg=(0.001) xtis=(3) 
            + xtid=(3) dmcg=(0e-006) dmci=(0e-006) dmdg=(0e-006) dmcgt=(0e-007) 
            + dwj=(0.0e-008) xgw=(0e-007) xgl=(0e-008) rshg=(0.4) gbmin=(1e-010) 
            + rbpb=(5) rbpd=(15) rbps=(15) rbdb=(15) rbsb=(15) ngcon=(1)

            // PMOS model, BSIM4 4.8.3
            .model p1 sp_bsim4v8 type=-1 version=4.8.3
            + binunit=(1) paramchk=(1) mobmod=(0) capmod=(2) igcmod=(1) 
            + igbmod=(1) geomod=(1) diomod=(1) rdsmod=(0) rbodymod=(1) 
            + rgatemod=(1) permod=(1) acnqsmod=(0) trnqsmod=(0) tnom=(27) 
            + toxe=(1.95e-009) toxp=(1.2e-009) toxm=(1.95e-009) dtox=(0.75e-9) 
            + epsrox=(3.9) wint=(5e-009) lint=(5.25e-009) ll=(0) wl=(0) lln=(1) 
            + wln=(1) lw=(0) ww=(0) lwn=(1) wwn=(1) lwl=(0) wwl=(0) xpart=(0) 
            + toxref=(1.95e-009) xl=(-30e-9) vth0=(-0.365) k1=(0.4) k2=(-0.01) 
            + k3=(0) k3b=(0) w0=(2.5e-006) dvt0=(1) dvt1=(2) dvt2=(-0.032) 
            + dvt0w=(0) dvt1w=(0) dvt2w=(0) dsub=(0.1) minv=(0.05) voffl=(0) 
            + dvtp0=(1e-009) dvtp1=(0.05) lpe0=(0) lpeb=(0) xj=(1.96e-008) 
            + ngate=(2e+020) ndep=(1.87e+018) nsd=(2e+020) phin=(0) cdsc=(0.000) 
            + cdscb=(0) cdscd=(0) cit=(0) voff=(-0.126) nfactor=(1.9) 
            + eta0=(0.0058) etab=(0) vfb=(0.55) u0=(0.00574) ua=(2.0e-009) 
            + ub=(0.5e-018) uc=(0) vsat=(70000) a0=(1.0) ags=(1e-020) a1=(0) 
            + a2=(1) b0=(-1e-020) b1=(0) keta=(-0.047) dwg=(0) dwb=(0) 
            + pclm=(0.12) pdiblc1=(0.001) pdiblc2=(0.001) pdiblcb=(3.4e-008) 
            + drout=(0.56) pvag=(1e-020) delta=(0.01) pscbe1=(8.14e+008) 
            + pscbe2=(9.58e-007) fprout=(0.2) pdits=(0.08) pditsd=(0.23) 
            + pditsl=(2.3e+006) rsh=(5) rdsw=(165) rsw=(85) rdw=(85) rdswmin=(0) 
            + rdwmin=(0) rswmin=(0) prwg=(3.22e-008) prwb=(6.8e-011) wr=(1) 
            + alpha0=(0.074) alpha1=(0.005) beta0=(30) agidl=(0.0002) 
            + bgidl=(2.1e+009) cgidl=(0.0002) egidl=(0.8) aigbacc=(0.012) 
            + bigbacc=(0.0028) cigbacc=(0.002) nigbacc=(1) aigbinv=(0.014) 
            + bigbinv=(0.004) cigbinv=(0.004) eigbinv=(1.1) nigbinv=(3) aigc=(0.69) 
            + bigc=(0.0012) cigc=(0.0008) aigsd=(0.0087) bigsd=(0.0012) 
            + cigsd=(0.0008) nigc=(1) poxedge=(1) pigcd=(1) ntox=(1) xrcrg1=(12) 
            + xrcrg2=(5) cgso=(1.5e-010) cgdo=(1.5e-010) cgbo=(2.56e-011) 
            + cgdl=(2.653e-10) cgsl=(2.653e-10) ckappas=(0.03) ckappad=(0.03) 
            + acde=(1) moin=(15) noff=(0.9) voffcv=(0.02) kt1=(-0.11) kt1l=(0) 
            + kt2=(0.022) ute=(-1.5) ua1=(4.31e-009) ub1=(7.61e-018) uc1=(-5.6e-011) 
            + prt=(0) at=(33000) fnoimod=(1) tnoimod=(0) jss=(0.0001) jsws=(1e-011) 
            + jswgs=(1e-010) njs=(1) ijthsfwd=(0.01) ijthsrev=(0.001) bvs=(10) 
            + xjbvs=(1) jsd=(0.0001) jswd=(1e-011) jswgd=(1e-010) njd=(1) 
            + ijthdfwd=(0.01) ijthdrev=(0.001) bvd=(10) xjbvd=(1) pbs=(1) 
            + cjs=(0.0005) mjs=(0.5) pbsws=(1) cjsws=(5e-010) mjsws=(0.33) 
            + pbswgs=(1) cjswgs=(3e-010) mjswgs=(0.33) pbd=(1) cjd=(0.0005) 
            + mjd=(0.5) pbswd=(1) cjswd=(5e-010) mjswd=(0.33) pbswgd=(1) 
            + cjswgd=(5e-010) mjswgd=(0.33) tpb=(0.005) tcj=(0.001) tpbsw=(0.005) 
            + tcjsw=(0.001) tpbswg=(0.005) tcjswg=(0.001) xtis=(3) xtid=(3) 
            + dmcg=(0e-006) dmci=(0e-006) dmdg=(0e-006) dmcgt=(0e-007) 
            + dwj=(0.0e-008) xgw=(0e-007) xgl=(0e-008) rshg=(0.4) gbmin=(1e-010) 
            + rbpb=(5) rbpd=(15) rbps=(15) rbdb=(15) rbsb=(15) ngcon=(1)
        """, 
        "testn.cir": """
            * DC
            .include models.inc
            m1 d g 0 b n1 w=10u l=0.06u m=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            *  nrs=1 nrd=1
            vgs g 0 dc=0.4
            vds d 0 dc=1.2
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15 nooptrans
            .control
                set filetype=binary
                * disable optran
                * optran 0 0 0 0 0 0
                *op
                dc vds -0.5 1.2 0.1 vgs -0.2 1.2 0.1
                * dc vds -0.5 1.2 100 vgs -0.2 1.2 100
                * dc vds 1.0 1.1 0.2 vgs 0 0.01 0.1
                write dcn.raw
                dc vgs 0 1.2 0.05 vbs 0.2 -1.2 -0.1
                write dcgbn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .include modelsva.inc
            n1 d g 0 b n1 w=10u l=0.06u _mfactor=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            * nrs=1 nrd=1
            vgs g 0 dc=0.4
            vds d 0 dc=1.2
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15 nooptrans
            .control
                pre_osdi bsim4v8.osdi
                set filetype=binary
                * disable optran
                * optran 0 0 0 0 0 0
                *op
                dc vds -0.5 1.2 0.1 vgs -0.2 1.2 0.1
                * dc vds -0.5 1.2 100 vgs -0.2 1.2 100
                * dc vds 1.0 1.1 0.2 vgs 0 0.01 0.1
                write dcnva.raw
                dc vgs 0 1.2 0.05 vbs 0.2 -1.2 -0.1
                write dcgbnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .include models.inc
            m1 d g 0 b p1 w=10u l=0.06u m=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            vgs g 0 dc=0
            vds d 0 dc=-0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                dc vds 0.5 -1.2 -0.1 vgs 0.2 -1.2 -0.1 
                write dcp.raw
                dc vgs 0 -1.2 -0.05 vbs 0.2 1.2 0.1
                write dcgbp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .include modelsva.inc
            n1 d g 0 b p1 w=10u l=0.06u _mfactor=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            vgs g 0 dc=0
            vds d 0 dc=-0.1
            vbs b 0 dc=0
            .options reltol=1e-12 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim4v8.osdi
                set filetype=binary
                dc vds 0.5 -1.2 -0.1 vgs 0.2 -1.2 -0.1 
                write dcpva.raw
                dc vgs 0 -1.2 -0.05 vbs 0.2 1.2 0.1
                write dcgbpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .include models.inc
            vdd vdd 0 dc=1.2
            m1 3 2 0 0 n1 l=0.1u w=2u m=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            rsource 1 2 100k
            rload 3 vdd 25k
            vin 1 0 ac 1 sin 0.35 10m 100meg
            .options reltol=1e-6 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                tran 10p 40n 
                write trann.raw
                ac dec 50 10 1t
                write acn.raw
                noise v(3) vin dec 50 10 1t 1
                setplot previous
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .include modelsva.inc
            vdd vdd 0 dc=1.2
            n1 3 2 0 0 n1 l=0.1u w=2u _mfactor=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            rsource 1 2 100k
            rload 3 vdd 25k
            vin 1 0 ac 1 sin 0.35 10m 100meg
            .options reltol=1e-6 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim4v8.osdi
                set filetype=binary
                tran 10p 40n 
                write trannva.raw
                ac dec 50 10 1t
                write acnva.raw
                noise v(3) vin dec 50 10 1t 1
                setplot previous
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .include models.inc
            vdd vdd 0 dc=1.2
            m1 3 2 vdd vdd p1 l=0.1u w=2u m=1 nrs=1 nrd=1 mult_i=1.05 mult_q=1.05 mult_q=1.1 mult_fn=1.2
            rsource 1 2 100k
            rload 3 0 25k
            vin 1 0 ac 1 sin 0.77 10m 100meg
            .options reltol=1e-5 vntol=1e-12 abstol=1e-15
            .control
                set filetype=binary
                tran 10p 40n 
                print vdd#branch[0]
                write tranp.raw
                ac dec 50 10 1t
                write acp.raw
                noise v(3) vin dec 50 10 1t 1
                setplot previous
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .include modelsva.inc
            vdd vdd 0 dc=1.2
            n1 3 2 vdd vdd p1 l=0.1u w=2u _mfactor=1 nrs=1 nrd=1 mult_i=1.05 mult_q=1.05 mult_q=1.1 mult_fn=1.2
            rsource 1 2 100k
            rload 3 0 25k
            vin 1 0 ac 1 sin 0.77 10m 100meg
            .options reltol=1e-5 vntol=1e-12 abstol=1e-15
            .control
                pre_osdi bsim4v8.osdi
                set filetype=binary
                tran 10p 40n 
                print vdd#branch[0]
                write tranpva.raw
                ac dec 50 10 1t
                write acpva.raw
                noise v(3) vin dec 50 10 1t 1
                setplot previous
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testinv.cir": """
            * Inverter
            .include models.inc
            m1 out in 0 0 n1 l=0.06u w=10u m=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            m2 out in d d p1 l=0.06u w=10u m=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            vdd d 0 dc 1.2
            vin in 0 dc 0 pulse 0 1.2 60p 60p 60p 1n 2n
            .options method=gear reltol=1e-8 abstol=1e-17 itl4=50
            .control
                set filetype=binary
                tran 0.1p 10n 0 0.1p 
                write traninv.raw
                *rusage all
            .endc
            .end
        """, 
        "testinvva.cir": """
            * Inverter - Verilog-A
            .include modelsva.inc
            n1 out in 0 0 n1 l=0.06u w=10u _mfactor=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            n2 out in d d p1 l=0.06u w=10u _mfactor=2 nrs=1 nrd=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            vdd d 0 dc 1.2
            vin in 0 dc 0 pulse 0 1.2 60p 60p 60p 1n 2n
            .options method=gear reltol=1e-8 abstol=1e-17 itl4=50
            .control
                pre_osdi bsim4v8.osdi
                set filetype=binary
                tran 0.1p 10n 0 0.1p 
                write traninvva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnqs.cir": """
            * NQS model
            .model nch nmos level=54 cgso=0 cgdo=0 cgsl=0 cgdl=0 cf=0 cgbo=0

            vg1 0 g1 pulse 2 -2 1m 10
            vg2 0 g2 pulse 2 -2 1m 10

            m_qs  0 g1 0 0 nch w=10.0u l=5.0u m=2 trnqsmod=0 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            m_nqs 0 g2 0 0 nch w=10.0u l=5.0u m=2 trnqsmod=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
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
            .model nch sp_bsim4v8 type=1 cgso=0 cgdo=0 cgsl=0 cgdl=0 cf=0 cgbo=0

            vg1 0 g1 pulse 2 -2 1m 10
            vg2 0 g2 pulse 2 -2 1m 10

            n_qs  0 g1 0 0 nch w=10.0u l=5.0u _mfactor=2 instance_trnqsmod=0 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            n_nqs 0 g2 0 0 nch w=10.0u l=5.0u _mfactor=2 instance_trnqsmod=1 mult_i=1.05 mult_q=1.1 mult_fn=1.2
            .options method=gear reltol=1e-8 abstol=1e-16 itl4=50
            .control
                pre_osdi bsim4v8.osdi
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
            # "skip": 1, 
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
            "trivial_allowed": True, 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise.m1", "onoise_n1", 1e-60), 
                ("onoise.m1.rd", "onoise_n1_rd", 1e-60), 
                ("onoise.m1.rs", "onoise_n1_rs", 1e-60), 
                ("onoise.m1.rg", "onoise_n1_rg", 1e-60), # Uncomment this if rgatemod!=3
                # ("onoise.m1.rg", "onoise_n1_rg3", 1e-60), # Uncomment this if rgatemod==3
                ("onoise.m1.rbsb", "onoise_n1_rbsb", 1e-60), 
                ("onoise.m1.rbdb", "onoise_n1_rbdb", 1e-60), 
                ("onoise.m1.rbps", "onoise_n1_rbps", 1e-60), 
                ("onoise.m1.rbpd", "onoise_n1_rbpd", 1e-60), 
                ("onoise.m1.rbpb", "onoise_n1_rbpb", 1e-60), 
                ("onoise.m1.id", "onoise_n1_id", 1e-60), 
                ("onoise.m1.igb", "onoise_n1_igb", 1e-60), 
                ("onoise.m1.igs", "onoise_n1_igs", 1e-60), 
                ("onoise.m1.igd", "onoise_n1_igd", 1e-60), 
                ("onoise.m1.1overf", "onoise_n1_flicker", 1e-60), 
                ("onoise.m1.corl", "onoise_n1_corl", 1e-60),                 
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
            "trivial_allowed": True, 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise.m1", "onoise_n1", 1e-60), 
                ("onoise.m1.rd", "onoise_n1_rd", 1e-60), 
                ("onoise.m1.rs", "onoise_n1_rs", 1e-60), 
                ("onoise.m1.rg", "onoise_n1_rg", 1e-60), # Uncomment this if rgatemod!=3
                # ("onoise.m1.rg", "onoise_n1_rg3", 1e-60), # Uncomment this if rgatemod==3
                ("onoise.m1.rbsb", "onoise_n1_rbsb", 1e-60), 
                ("onoise.m1.rbdb", "onoise_n1_rbdb", 1e-60), 
                ("onoise.m1.rbps", "onoise_n1_rbps", 1e-60), 
                ("onoise.m1.rbpd", "onoise_n1_rbpd", 1e-60), 
                ("onoise.m1.rbpb", "onoise_n1_rbpb", 1e-60), 
                ("onoise.m1.id", "onoise_n1_id", 1e-60), 
                ("onoise.m1.igb", "onoise_n1_igb", 1e-60), 
                ("onoise.m1.igs", "onoise_n1_igs", 1e-60), 
                ("onoise.m1.igd", "onoise_n1_igd", 1e-60), 
                ("onoise.m1.1overf", "onoise_n1_flicker", 1e-60), 
                ("onoise.m1.corl", "onoise_n1_corl", 1e-60),  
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
    pats = [
        compiler.ccblk("if (createNode != 0  && here->BSIM4dNodePrime == 0) _; else _;"), 
        compiler.ccblk("if (createNode != 0  && here->BSIM4sNodePrime == 0) _; else _;")
    ]
    names = [ "createnode_d", "createnode_s" ]
    ndx = 0
    for name, pat in zip(names, pats):
        for n, p, _ in astlib.Hierarchy(sfunc).matches(
            node=pat, wildcard="_"
        ):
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

    # Change internal node creation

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
    # when xpart<0 (undocumented in bsim_4.8.3 manual)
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
    # Scaling with mult_i and mult_q happens only in RHS and Jacobian contributions
    # Safe to remove beacuse we construct RHS contributions manually. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("mult_i"))
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("mult_q"))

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
    
    # In noise function we have 
    #  Swi = T10 / T11 * here->BSIM4cd * here->BSIM4cd;
    #  T1 = Swi + Ssi;
    # SSi is produced by Eval1ovFNoise() and has 
    # a pow(freq, model->BSIM4ef) term in the denominator. 
    # 
    # T11 is proportional to pow(data->freq, model->BSIM4ef)
    # so Swi has a pow(data->freq, model->BSIM4ef) term in 
    # the denominator. 
    # Therefore T1 has a pow(data->freq, model->BSIM4ef) term 
    # in the denominator. 
    # Flicker noise is computed as
    #   (Ssi * Swi) / T1
    # and therefore has pow(data->freq, model->BSIM4ef) term in
    # the denominator. 
    # We remove the pow(data->freq, model->BSIM4ef) term from 
    # Eval1ovFNoise() and T11. We compensate by 
    # dividing (SSi * Swi) / T1 with pow(data->freq, model->BSIM4ef). 
    
    # Eval1ovFNoise()
    # Remove EffFreq = pow(freq, model->BSIM4ef); from expressions
    efn = astlib.func_def(dstl.data["ast"]["noise"], "Eval1ovFNoise")
    transform.eliminate_declarations(efn, "EffFreq")
    transform.eliminate_assignments(efn, "EffFreq")

    # Remove declaration of pParam and all assignments to pParam
    transform.eliminate_declarations(efn, "pParam")
    transform.eliminate_assignments(efn, "pParam")

    # Replace with x*EffFreq with x in Eval1ovFNoise()
    pat = compiler.ccex("_*EffFreq")
    for n1, p1, _ in astlib.Hierarchy(efn).matches(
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
    #   _ * pow(data->freq, model->BSIM4ef) 
    # with
    #   _
    pat = compiler.ccex("T11 = _")
    freqpat = compiler.ccex("_ * pow(data->freq, model->BSIM4ef)")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        for n2, p2, _ in astlib.Hierarchy(p1).matches(node=freqpat, wildcard="_"):
            p2.replace(n2.left)

    # Divide (mult_fn * (Ssi * Swi)) / T1 with pow(data->freq, model->BSIM4ef)
    pat = compiler.ccex("mult_fn * (Ssi * Swi) / T1")
    freqpow = compiler.ccex("pow(data->freq, model->BSIM4ef)")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        p1.replace(c_ast.BinaryOp("/", n1, copy.deepcopy(freqpow)))

    # Flicker noise contribuition 
    #   += 0.0 
    # should be
    #   += 0.0 / pow(data->freq, model->BSIM4ef)
    pat = compiler.ccex("_ *= 0.0")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        n1.rvalue = c_ast.BinaryOp("/", c_ast.Constant("double", "0.0"), copy.deepcopy(freqpow))

    # Inline Eval1ovFNoise()
    transform.inline_function(efn, nfunc, n=0, retval_name="efn_retval")

    # Find first call to NevalSrc2, go up to enclosing If, replace it 
    # with computation of tn2dspsd and tn2gspsd
    n1, p1, h1 = astlib.Hierarchy(nfunc).first(
        node=compiler.ccex("NevalSrc2(_, _, _, _, _, _, _, _, _, _, _)"),
        wildcard="_"
    )
    
    # Look for enclosing if
    for ph in reversed(h1):
        node = ph.node()
        if isinstance(node, c_ast.If):
            # Replace with PSD claculation code placeholder
            ph.replace(c_ast.ID("PLACEHOLDER_NOISE_CALC"))
    
    # Look for enclosing case
    for ph in reversed(h1):
        node = ph.node()
        if isinstance(node, c_ast.Case):
            # Zap assignments to omega T5, T6, T7
            for n2, p2, _ in astlib.Hierarchy(ph).matches(
                lambda node: isinstance(node, c_ast.Assignment) and
                isinstance(node.lvalue, c_ast.ID) and 
                node.lvalue.name in [ "omega", "T5", "T6", "T7" ]
            ):
                p2.replace(c_ast.EmptyStatement())
            
            # Zap only in this case
            break
    
    # When chain assignments were broken, we get from a=b=0; 
    # b=0; a=b; Replace a=b; with a=0;
    for ass_str in [ "noizDens[3] = noizDens[4]", "noizDens[6] = noizDens[7]" ]:
        pat = compiler.ccex(ass_str)
        for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
            n1.rvalue = c_ast.Constant("double", "0.0");
    
    # Find all noizDens[_] = 0.0, remove them
    pat = compiler.ccex("noizDens[_] = _")
    for n1, p1, _ in astlib.Hierarchy(nfunc).matches(node=pat, wildcard="_"):
        val = evaluate.eval_expr(n1.rvalue)
        if val is not None and val==0:
            p1.replace(c_ast.EmptyStatement())
    
    # print(compiler.dump_c(nfunc))
    # 1/0

    
def customize_post(dstl, config):
    # Prepare translator for size dependent parameters structure
    xlat = b4sd_xlat(dstl)
    
    # Temp function
    tfunc = astlib.func_def(dstl.data["ast"]["temp"], config["temp_func"])

    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])

    # Find DEVfetlim() calls that limit vges, vgmd, vged, vgmd
    # Replace last argument (limited) with dummy_limited
    # Limiting may slow down the change in vgs, but since gate current is 0
    # vges may experience abrupt changes that cannot be reduced with limiting
    # so setting the limited flag can lead to nonconvergece. 
    
    # Add a dummy limited flag for DEVfetlim() that is applied to external vges, vged
    key = dstl._c_add("load", "dummy_limited", { "type": "int" }, with_index=True)
    dstl.data["dummy_limited_var"] = dstl._va_add("load", key)
    
    # Build list of translated names for vges, vgmd, vged, vgmd
    namelist = [ dstl.cname["load"][key]["vaname"] for key in [("vges", 0), ("vgmd", 0), ("vged", 0), ("vgmd", 0)] ]

    # Change last argument to dummy_limited    
    for node, _, _ in astlib.Hierarchy(lfunc).matches(
        lambda node: isinstance(node, c_ast.FuncCall) and 
        isinstance(node.name, c_ast.ID) and 
        node.name.name=="DEVfetlim" and 
        isinstance(node.args.exprs[0], c_ast.ID) and
        node.args.exprs[0].name in namelist
    ):
        node.args.exprs[-1].name = dstl.data["dummy_limited_var"]

    # Noise function
    nfunc = astlib.func_def(dstl.data["ast"]["noise"], config["noise_func"])

    # Translate size dependent parameters structure references
    var_xlat = { "pParam": "sdstruct" }
    transform.StructRefTranslator(var_xlat, xlat)(tfunc)
    transform.StructRefTranslator(var_xlat, xlat)(lfunc)
    transform.StructRefTranslator(var_xlat, xlat)(nfunc)
    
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
    