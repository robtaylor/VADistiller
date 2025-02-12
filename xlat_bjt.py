# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# BJT configuration and conversion

import re, importlib
from pycparser import c_ast

from vadistiller import astlib, transform, compiler, valimit

common = importlib.import_module("xlat_cfg")

def ic_sel(p, dstl):
    """
    *p* .. parameter descriptor
    *dstl* .. distiller object

    Returns True if IF_SET flag is set. 
    
    This function is used for distinguishing parameter ic (initial condition)
    and opvar ic (collector current). 
    """
    return p["flags"] & dstl.code2pflag["IF_SET"]

config = {
    # Input files
    "input_files": {
        # tag: file
        "defs":   "bjt/bjtdefs.h", 
        "dev":    "bjt/bjt.c",  
        "param":  "bjt/bjtparam.c",  
        "mparam": "bjt/bjtmpar.c",  
        "ask":    "bjt/bjtask.c", 
        "mask":   "bjt/bjtmask.c", 
        "setup":  "bjt/bjtsetup.c",  
        "temp":   "bjt/bjttemp.c",  
        "load":   "bjt/bjtload.c", 
        "noise":  "bjt/bjtnoise.c", 
    }, 
    # Tree patches applied to loaded files
    "tree_patches": {
        # tag: patches list
        "load": [
            (
                """
                cc=0;
                cex=cbe;
                gex=gbe;
                if(ckt->CKTmode & (MODETRAN | MODEAC) && model->BJTexcessPhaseFactor != 0) {
                    arg1=ckt->CKTdelta/model->BJTexcessPhaseFactor;
                    arg2=3*arg1;
                    arg1=arg2*arg1;
                    denom=1+arg1+arg2;
                    arg3=arg1/denom;
                    if(ckt->CKTmode & MODEINITTRAN) {
                        *(ckt->CKTstate1 + here->BJTcexbc)=cbe/qb;
                        *(ckt->CKTstate2 + here->BJTcexbc)=
                                *(ckt->CKTstate1 + here->BJTcexbc);
                    }
                    cc=(*(ckt->CKTstate1 + here->BJTcexbc)*(1+ckt->CKTdelta/
                            ckt->CKTdeltaOld[1]+arg2)-
                            *(ckt->CKTstate2 + here->BJTcexbc)*ckt->CKTdelta/
                            ckt->CKTdeltaOld[1])/denom;
                    cex=cbe*arg3;
                    gex=gbe*arg3;
                    *(ckt->CKTstate0 + here->BJTcexbc)=cc+cex/qb;
                }
                /*
                *   determine dc incremental conductances
                */
                cc=cc+(cex-cbc)/qb-cbc/here->BJTtBetaR-cbcn;
    """, "PLACEHOLDER_NQS;"
            ), 
            # ddt operator is not allowed in conditionals
            (
            """
                if (model->BJTintCollResistGiven) {
                    error = NIintegrate(ckt,&geq,&ceq,Qbcx_Vbcx,here->BJTqbcx);
                    if(error) return(error);
                    gbcx = geq;
                    cbcx = *(ckt->CKTstate0 + here->BJTcqbcx);
                }
    """, 
    """
                error = NIintegrate(ckt,&geq,&ceq,Qbcx_Vbcx,here->BJTqbcx);
                if(error) return(error);
                gbcx = geq;
                cbcx = *(ckt->CKTstate0 + here->BJTcqbcx);
    """
            ), 
            # equivalent conductance of a capacitor, no need to multiply it with CKTag[0]
            # Is this a bug in BJT model? 
            (
                "geqcb=geqcb*ckt->CKTag[0];", 
                ";"
            ),
            # Store DC currents for use in noise model
            (
                "cb=cb+*(ckt->CKTstate0 + here->BJTcqbe);", 
                "here->BJTdcBaseCurrent=cb; cb=cb+*(ckt->CKTstate0 + here->BJTcqbe);"
            ), 
            (
                "cc=cc-*(ckt->CKTstate0 + here->BJTcqbc);", 
                "here->BJTdcCollectorCurrent=cc; cc=cc-*(ckt->CKTstate0 + here->BJTcqbc);"
            ),
        ], 
        "noise": [
            # Use resistive current from grafted fields
            (
                "*(ckt->CKTstate0 + inst->BJTcc);", 
                "inst->BJTdcCollectorCurrent;"
            ), 
            (
                "*(ckt->CKTstate0 + inst->BJTcb);", 
                "inst->BJTdcBaseCurrent;"
            ), 
        ] if common.config["simplified_noise"]==True else []
    },
    # Comments added to the generated .va file
    "comments": """
Parameter off was removed. Bypassing is not available in Verilog-A. 

Device type is set by the type parameter to NPN (1) o PNP (-1). 

Model parameter subs chooses whether the device is vertical 
(1, default) or lateral (-1). 

Opvars is and csub were renamed to isubs and csubs due to conflicts 
with model parameters is and csub. 

Input instance parameter ic was removed. Initial conditions should be 
set via the simulator's initial conditions mechanism. 

Opvars geqcb, geqbx, and gcsub were removed as equivalent conductances 
of capacitors are not available in Verilog-A. 

Opvars for accessing node numbers (*node) were removed. 

Opvars ic, ib, ie, isubs, and p cause an internal node to be added to 
the model. They were removed. If you need them comment out the appropriate 
sections of VAStill config and rebuild the model. 

The Weil-McNamee excess phase model has been implemented using the 
McAndrew-Huszka-Coram approach. The model adds two internal nodes (xf1 and 
xf2) when the excess phase parameter (ptf) is nonzero. 
""", 
    "va_file": "bjt.va", 
    "va_module": "sp_bjt", 
    # Verilog-A terminal names
    "terminals": [ 
        "c", 
        "b", 
        "e", 
        "sub"
    ], 
    # Internal node translation from SPICE3 to Verilog-A names
    "internals_xlat": { 
        "collCX": "cx_int", # extra internal collector node when the quasi-saturation 
                            # model extension is activated by specifying 
                            # RCO, VO, GAMMA and QCO
        "collector": "c_int", 
        "base": "b_int", 
        "emitter": "e_int", 
        "sub_con": "sub_con", # substrate connection, either base (lateral) or collector (vertical)
        "xf1": "xf1", # Weil-McNamee NQS model internal node
        "xf2": "xf2"  # Weil-McNamee NQS model internal node
    }, 
    # Internal flow node translation from SPICE3 to Verilog-A branch names
    "flows_xlat": {}, 
    # Grafted internal nodes, a set with entries of the form
    # (Verilog-A node name, node field name)
    "graft_internals": {
        # Substrate connection node (either base or collector)
        # Colapses with base or collector depending on subs mudel parameter
        # BJTsubstConNode field name is needed for the converter to recognize 
        # the contributions to RHS and matrix. 
        ("sub_con", "BJTsubstConNode"), 
        # Internal nodes for Weil's NQS approximation 
        # Collapse to ground if BJTexcessPhase model parameter is 0
        # Must list them in internals_xlat in order for them to be dumped in VA file
        # Field name is seto no None because these nodes are never used in C code. 
        ("xf1", None), 
        ("xf2", None), 
    },
    # Grafted matrix entries, dictionary of the form
    # matrix_entry_field : (node1_field, node2_field)
    "graft_matrix_entries": {
        # We need this virtual matrix entry for the sub_con node 
        # that will collapse either to base or to collector
        "BJTsubstConSubstConPtr": ("BJTsubstConNode", "BJTsubstConNode"), 
    }, 
    # Verilog-A names of terminals that should be grounded if not connected
    "ground_unconnected_terminals": [], 
    # Data structures
    "structures": {
        # cname: name, VA disambiguation prefix, tag, struct name
        "mod": [ "model", "m", "defs", "BJTmodel" ], 
        "inst": [ "instance", "i", "defs", "BJTinstance" ], 
    },
    # Graft c namespace entries
    "graft_cname": {
        "mod": [
            # type, name
            ("int", "BJTtype"), 
        ], 
        "inst": [
            ("double", "BJTdcCollectorCurrent"), 
            ("double", "BJTdcBaseCurrent"), 
            ("double", "xfinput"), 
            ("double", "xfoutput"), 
            ("double", "tdrel"), 
            ("double", "tdscale"), 
        ]
    },
    # Model and instance parameters table
    "model_params_table": "BJTmPTable", 
    "instance_params_table": "BJTpTable", 
    # Ignore C namespace entries
    "ignore" : {
        "state": [
            # Need to ignore these because sensitivity states clash with ordinary states
            re.compile("^BJTsens")
        ], 
        "mpar": [
            re.compile("^npn$"), 
            re.compile("^pnp$"), 
            # Comment out if you want to have model opvars
            # re.compile("^invearlyvoltf$"), 
            # re.compile("^invearlyvoltr$"), 
            # re.compile("^invrollofff$"), 
            # re.compile("^invrolloffr$"), 
            # re.compile("^collectorconduct$"), 
            # re.compile("^emitterconduct$"), 
            # re.compile("^transtimevbcfact$"), 
            # re.compile("^excessphasefactor$"), 
        ], 
        "ipar": [ 
            re.compile("^sens_.+"), 
            re.compile("^thermal$"), # no self-heating model
            re.compile("^m$"), re.compile("^off$"), 
            # No initial condition - ignore input parameter named "ic", 
            # but keep output parameter "ic" in the list
            (
                re.compile("^ic$"), 
                ic_sel
            ), 
            re.compile("^icvbe$"), re.compile("^icvce$"), 
            # Equivalent conductances of capacitors make no sense in Verilog-A
            re.compile("^geqcb$"), 
            re.compile("^geqbx$"), 
            re.compile("^gcsub$"), 
            # Opvars for accessing nodes
            re.compile("^.*node$"), 
            # Comment out if you want opvars for bjt currents and power
            # Adds extra internal nodes to the bjt
            re.compile("^ic$"), 
            re.compile("^ib$"), 
            re.compile("^ie$"), 
            re.compile("^isubs$"), 
            re.compile("^p$"), 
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
        "is": "isubs",
        "csub": "csubs",
    }, 
    "model_params_rename": {}, 
    # Multiplier instance parameter name
    "multiplier_parameter": "m", 
    # Graft model and instance parameters (updates a parameter that exists)
    "graft_model_params": {
        "type": {
            "descr": "N-type (1) or P-type (-1)", 
            "type": "int", 
            "opvar": False, 
            "default": "1",
            "member_name" : "BJTtype", 
            "vascript": "BJTtype = type;", 
        }, 
        "subs": {
            "descr": "vertical (1) or lateral (-1)", 
            "type": "int", 
            "opvar": False,
            "default": "1", 
            "member_name" : "BJTsubs", 
            "vascript": "BJTsubs = subs;", 
        }, 
    },
    "graft_instance_params": {
        **({
            "ic": {
                "type": "double", 
                "opvar": True, 
                "vascript": "ic = [#state,BJTcc#] * [#mod,BJTtype#];", 
            }, 
            "ib": {
                "type": "double", 
                "opvar": True, 
                "vascript": """
    ib = [#state,BJTcb#];
    if ([#mod,BJTsubs#]==-1) begin // lateral
    ib = ib - [#state,BJTcdsub#] - [#state,BJTcqsub#];
    end
    ib = ib * [#mod,BJTtype#];
    """
            }, 
            "ie": {
                "type": "double", 
                "opvar": True, 
                "vascript": """
    ie = -[#state,BJTcc#] -[#state,BJTcb#];
    if ([#mod,BJTsubs#]==1) begin // vertical
    ie = ie + [#state,BJTcdsub#] + [#state,BJTcqsub#];
    end
    ie = ie * [#mod,BJTtype#];
    """
            }, 
            "isubs": {
                "type": "double", 
                "opvar": True, 
                "vascript": "isubs = -[#mod,BJTsubs#] * ([#state,BJTcqsub#] + [#state,BJTcdsub#]) * [#mod,BJTtype#];"
            }, 
        } if common.config["opvars_intnodes"]==True else {}), 
        # Capacitances that were stored in the state vector by SPICE3
        # This is the same ugly kludge as in the bjt model
        # Fortunately they are also stored in instance fields
        "cqbe": {
            "vascript": "cqbe = [#inst,BJTcapbe#];"
        }, 
        "cqbc": {
            "vascript": "cqbc = [#inst,BJTcapbc#];"
        }, 
        "cqsub": {
            "vascript": "cqsub = [#inst,BJTcapsub#];"
        }, 
        "cqbx": {
            "vascript": "cqbx = [#inst,BJTcapbx#];"
        }, 
        # BJTcexbc is used in the Weil's approximation for storing state
        # geqcb seems to be some kind of capacitance (tf*conductance). 
        # geqcb is stored in state BJTcexbc when small signal parameters are stored . 
        # (not relevant for Verilog-A model). But this same value seems to be returned 
        # as cexbc parameter (opvar). 
        # Later it is multiplied with CKTag[0] to produce an equivalent conductance 
        # of a capacitor. Because we removed multiplication with CKTag[0] geqcb now 
        # seems to be the value of a capacitance returned as cexbc. 
        "cexbc": {
            "vascript": "cexbc = [#load,0,geqcb#];"
        }, 
    }, 
    # Function names
    "instance_param_write_func": "BJTparam",
    "model_param_write_func": "BJTmParam", 
    "instance_param_read_func": "BJTask", 
    "model_param_read_func": "BJTmAsk", 
    "setup_func": "BJTsetup", 
    "temp_func": "BJTtemp", 
    "load_func": "BJTload", 
    "noise_func": "BJTnoise", 
    # Verbatim Verilog-A functions
    "verbatim_va_functions": [
        valimit.DEVlimitInit, 
        valimit.DEVlimitOldGet, 
        valimit.DEVlimitNewSet, 
        valimit.DEVpnjlim, 
    ], 
    # Do not tag reactive part of model
    "tag_react_model": False, 
    # Verilog-A fragments that will replace select identifiers
    "output_va_fragments": {
        # Retrieves the previous state of V(a_int,c) for limiting
        "PLACEHOLDER_INPUT_BEFORE": """
[#state,BJTvbe#] = [#mod,BJTtype#] * $limit(V(b_int, e_int), DEVlimitOldGet);
[#state,BJTvbc#] = [#mod,BJTtype#] * $limit(V(b_int, c_int), DEVlimitOldGet);
[#state,BJTvsub#] = [#load,0,ttype#] * $limit(V(sub, sub_con), DEVlimitOldGet);

        """, 
        # Stores the new state of v(a_int,c) for limiting
        # Takes care of limiting initialization
        "PLACEHOLDER_INPUT_AFTER": """
if (initialize_limiting()) begin
    [#load,0,vbe#] = [#inst,BJTtVcrit#];
    [#load,0,vbcx#] = 0;
    [#load,0,vbc#] = [#load,0,vbcx#];
    [#load,0,vbx#] = 0;
    [#load,0,vsub#] = [#load,0,vbx#];
    [#load,0,vrci#] = 0;
end
[#load,0,vbe#] = [#mod,BJTtype#] * $limit(V(b_int, e_int), DEVlimitNewSet, [#mod,BJTtype#] * [#load,0,vbe#], [#load,0,limited#]);
[#load,0,vbc#] = [#mod,BJTtype#] * $limit(V(b_int, c_int), DEVlimitNewSet, [#mod,BJTtype#] * [#load,0,vbc#], [#load,0,limited#]);
[#load,0,vsub#] = [#load,0,ttype#] * $limit(V(sub, sub_con), DEVlimitNewSet, [#load,0,ttype#] * [#load,0,vsub#], [#load,0,limited#]);
        """, 
        "PLACEHOLDER_NQS": """
//
// Weil-McNamee model of excess phase
// Impelemnted as suggested by McAndrew, Huszka, and Coramž
// Excess group delay [s]: BJTexcessPhaseFactor = TD0 = ptf*pi/180*tf
//
[#inst,xfinput#] = [#load,0,cbe#]/[#load,0,qb#];
[#inst,tdscale#] = [#const,voltol#]/[#const,curtol#];
[#inst,tdrel#] = 1.0;
I(xf1) <+ ([#inst,tdscale#]*xfinput-V(xf2))/[#inst,tdrel#] - ddt([#mod,BJTexcessPhaseFactor#]*V(xf1));
I(xf2) <+ (V(xf1)-V(xf2)/[#inst,tdrel#]-ddt([#mod,BJTexcessPhaseFactor#]*V(xf2)/3));
[#inst,xfoutput#] = V(xf2)/[#inst,tdscale#];
if ([#mod,BJTexcessPhaseFactor#] == 0) begin
  // Zero excess phase
  [#load,0,cex#] = [#load,0,cbe#];
  [#load,0,gex#] = [#load,0,gbe#];
  [#load,0,cc#] = ([#load,0,cbe#]-[#load,0,cbc#])/[#load,0,qb#] - [#load,0,cbc#]/[#inst,BJTtBetaR#] - [#load,0,cbcn#];
end else begin
  // Nonzero excess phase
  [#load,0,cex#] = [#load,0,cbe#];
  [#load,0,gex#] = [#load,0,gbe#];
  [#load,0,cc#] = [#inst,xfoutput#]-[#load,0,cbc#]/[#load,0,qb#] - [#load,0,cbc#]/[#inst,BJTtBetaR#] - [#load,0,cbcn#];
end
//
// End of Weil-McNamee model
//
""",
    }, 
    # Output code segments (ast_tag, function_name)
    "code_segments": [
        ( "setup", "BJTsetup" ), 
        ( "temp", "BJTtemp" ), 
        ( "load", "BJTload" ), 
        ( "noise", "BJTnoise" ), 
    ], 
    # Custom Verilog-A code to dump after converted segments
    "va_code": {
        # Ground sub node if it is not connected
        # Ground xf1 and xf2 if excess phase is 0 
        "setup": """
if (!$port_connected(sub)) begin
  V(sub) <+ 0;
end
if (BJTexcessPhase==0) begin
  V(xf1) <+ 0;
  V(xf2) <+ 0;
end
        """
    }, 
    # Members of ckt structure that will be stored in constants
    "va_uses_ckt_member": {
        ("CKTvoltTol", "const"), 
        ("CKTabstol", "const"), 
    }, 
}

validation = {
    "files": {
        "testn.cir": """
            * DC
            .model t2n2222 npn subs=1 
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            q1 c b 0 t2n2222 m=2 area=3
            vbe b 0 0
            vce c 0 0
            .control
                set filetype=binary
                dc vbe 0.6 0.8 0.05 vce 0 2 0.01
                write dcn.raw
                *rusage all
            .endc
            .end
        """, 
        "testnva.cir": """
            * DC - Verilog-A
            .model t2n2222 sp_bjt type=1 subs=1 
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            n1 c b 0 t2n2222 m=2 area=3
            vbe b 0 0
            vce c 0 0
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                dc vbe 0.6 0.8 0.05 vce 0 2 0.01
                write dcnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testp.cir": """
            * DC
            .model t2n2907a pnp subs=1 
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            q1 c b 0 t2n2907a m=2 area=3
            vbe b 0 0
            vce c 0 0
            .control
                set filetype=binary
                dc vbe -0.6 -0.8 -0.05 vce 0 -2 -0.01
                write dcp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpva.cir": """
            * DC - Verilog-A
            .model t2n2907a sp_bjt type=-1 subs=1 
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            n1 c b 0 t2n2907a m=2 area=3
            vbe b 0 0
            vce c 0 0
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                dc vbe -0.6 -0.8 -0.05 vce 0 -2 -0.01
                write dcpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnamp.cir": """
            * Amp
            .model t2n2222 npn subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            vcc 1 0 10
            rc 1 c 5.6k
            q1 c b e t2n2222 m=2 area=3
            re e 0 1k
            rb 1 b 1meg
            c1 in b 1u
            cblk e 0 100u
            vin in 0 0 ac=1 sin 0 10m 1k
            * Avoid trapezoidal ringing
            .options method=gear
            .control
                set filetype=binary
                tran 1u 420m 400m 10u uic
                write trann.raw
                ac dec 50 0.1 1g
                write acn.raw
                noise v(c) vin dec 50 1 1g 1
                setplot noise1
                write noisen.raw
                *rusage all
            .endc
            .end
        """, 
        "testnampva.cir": """
            * Amp - Verilog-A
            .model t2n2222 sp_bjt type=1 subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            vcc 1 0 10
            rc 1 c 5.6k
            n1 c b e t2n2222 m=2 area=3
            re e 0 1k
            rb 1 b 1meg
            c1 in b 1u
            cblk e 0 100u
            vin in 0 0 ac=1 sin 0 10m 1k
            * Avoid trapezoidal ringing
            .options method=gear
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                tran 1u 420m 400m 10u uic
                write trannva.raw
                ac dec 50 0.1 1g
                write acnva.raw
                noise v(c) vin dec 50 1 1g 1
                setplot noise1
                write noisenva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpamp.cir": """
            * Amp
            .model t2n2907a pnp subs=1
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            vcc 1 0 10
            rc 0 c 5.6k
            q1 c b e t2n2907a m=2 area=3
            re e 1 1k
            rb 0 b 1meg
            c1 in b 1u
            cblk e 1 100u
            vin in 0 0 ac=1 sin 0 10m 1k
            * Avoid trapezoidal ringing
            .options method=gear
            .control
                set filetype=binary
                tran 1u 420m 400m 10u uic
                write tranp.raw
                ac dec 50 0.1 1g
                write acp.raw
                noise v(c) vin dec 50 1 1g 1
                setplot noise1
                write noisep.raw
                *rusage all
            .endc
            .end
        """, 
        "testpampva.cir": """
            * Amp - Verilog-A
            .model t2n2907a sp_bjt type=-1 subs=1
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            vcc 1 0 10
            rc 0 c 5.6k
            n1 c b e t2n2907a m=2 area=3
            re e 1 1k
            rb 0 b 1meg
            c1 in b 1u
            cblk e 1 100u
            vin in 0 0 ac=1 sin 0 10m 1k
            * Avoid trapezoidal ringing
            .options method=gear
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                tran 1u 420m 400m 10u uic
                write tranpva.raw
                ac dec 50 0.1 1g
                write acpva.raw
                noise v(c) vin dec 50 1 1g 1
                setplot noise1
                write noisepva.raw
                *rusage all
            .endc
            .end
        """, 
        "testninv.cir": """
            * Inverter
            .model t2n2222 npn subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            vcc 1 0 5
            rc 1 c 1k
            q1 c b 0 t2n2222 m=2 area=3
            vin in 0 pulse 0 5 1n 0.1n 0.1n 2u 4u
            rin in b 1k
            .options method=gear reltol=1e-5 itl4=50
            .control
                set filetype=binary
                tran 0.1n 10u uic
                write traninvn.raw
                *rusage all
            .endc
            .end
        """, 
        "testninvva.cir": """
            * Inverter - Verilog-A
            .model t2n2222 sp_bjt type=1 subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1
            vcc 1 0 5
            rc 1 c 1k
            n1 c b 0 t2n2222 m=2 area=3
            vin in 0 pulse 0 5 1n 0.1n 0.1n 2u 4u
            rin in b 1k
            .options method=gear reltol=1e-5 itl4=50
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                tran 0.1n 10u uic
                write traninvnva.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinv.cir": """
            * Inverter
            .model t2n2907a pnp subs=1
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            )
            vcc 1 0 5
            rc 0 c 1k
            q1 c b 1 t2n2907a m=2 area=3
            vin in 0 pulse 0 5 1n 0.1n 0.1n 2u 4u
            rin in b 1k
            .options method=gear reltol=1e-5 itl4=50
            .control
                set filetype=binary
                tran 0.1n 10u uic
                write traninvp.raw
                *rusage all
            .endc
            .end
        """, 
        "testpinvva.cir": """
            * Inverter - Verilog-A
            .model t2n2907a sp_bjt type=-1 subs=1
                + is=60.7f nf=1.00 bf=312 vaf=139 
                + ikf=0.219 ise=26.0p ne=2.00 br=4.00 nr=1.00 
                + var=20.0 ikr=0.540 re=85.8m rb=0.343 rc=34.3m 
                + xtb=1.5 cje=50.4p vje=1.10 mje=0.500 cjc=23.1p vjc=0.300 
                + mjc=0.300 tf=758p tr=7n eg=1.12 kf=0.032f af=1
            )
            vcc 1 0 5
            rc 0 c 1k
            n1 c b 1 t2n2907a m=2 area=3
            vin in 0 pulse 0 5 1n 0.1n 0.1n 2u 4u
            rin in b 1k
            .options method=gear reltol=1e-5 itl4=50
            .control
                pre_osdi bjt.osdi
                set filetype=binary
                tran 0.1n 10u uic
                write traninvpva.raw
                *rusage all
            .endc
            .end
        """, 
        "testnqs.cir": """
            * NQS test
            .model t2n2222 npn subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1 ptf=0
            vcc c 0 5
            ib 0 b 10u ac=1
            q1 c b 0 t2n2222
            .control
                set units=radians
                destroy all
                set filetype=binary
                ac dec 1000 10 4meg
                let ph=unwrap(phase(-i(vcc)))
                altermod t2n2222 ptf = 20n/0.5n*180/3.14159265
                ac dec 1000 10 4meg
                let ph=unwrap(phase(-i(vcc)))
                let exph=ph-ac1.ph
                let tg = deriv(exph)/2/pi
                * plot tg
                write acnqs.raw
                *rusage all
            .endc
            .end
        """, 
        "testnqsva.cir": """
            * NQS test
            .model t2n2222 sp_bjt type=1 subs=1
                + is=19f bf=150 vaf=100 ikf=0.18 ise=50p 
                + ne=2.5 br=7.5 var=6.4 ikr=12m isc=8.7p
                + nc=1.2 rb=50 re=0.4 rc=0.3 cje=26p tf=0.5n 
                + cjc=11p tr=7n xtb=1.5 kf=0.032f af=1 ptf=0
            vcc c 0 5
            ib 0 b 10u ac=1
            n1 c b 0 t2n2222
            .control
                pre_osdi bjt.osdi
                set units=radians
                destroy all
                set filetype=binary
                ac dec 1000 10 4meg
                let ph=unwrap(phase(-i(vcc)))
                altermod t2n2222 ptf = 20n/0.5n*180/3.14159265
                ac dec 1000 10 4meg
                let ph=unwrap(phase(-i(vcc)))
                let exph=ph-ac1.ph
                let tg = deriv(exph)/2/pi
                * plot tg
                write acnqsva.raw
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
                ("i(vce)", "i(vce)", 1e-12), 
                ("i(vbe)", "i(vbe)", 1e-12), 
            ]
        }, 
        {	
            "file1": ("dcp.raw", 0), 
            "file2": ("dcpva.raw", 0), 
            "vectors": [ 
                ("i(vce)", "i(vce)", 1e-12), 
                ("i(vbe)", "i(vbe)", 1e-12), 
            ]
        }, 
        {	
            "file1": ("trann.raw", 0, "time"), 
            "file2": ("trannva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 0, 
            "vectors": [ 
                ("v(c)", "v(c)", 1e-6), 
                ("i(vcc)", "i(vcc)", 1e-12), 
            ]
        },
        {	
            "file1": ("acn.raw", 0), 
            "file2": ("acnva.raw", 0), 
            "vectors": [ 
                ("v(c)", "v(c)", 1e-6), 
                ("i(vcc)", "i(vcc)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisen.raw", 0), 
            "file2": ("noisenva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_q1", "onoise_n1", 1e-60), 
                ("onoise_q1_rc", "onoise_n1_rc", 1e-60), 
                ("onoise_q1_rb", "onoise_n1_rb", 1e-60), 
                ("onoise_q1_re", "onoise_n1_re", 1e-60), 
                ("onoise_q1_ic", "onoise_n1_ic", 1e-60), 
                ("onoise_q1_1overf", "onoise_n1_flicker", 1e-60), 
            ]
        },
        {	
            "file1": ("tranp.raw", 0, "time"), 
            "file2": ("tranpva.raw", 0, "time"), 
            "interpolate": True, 
            "skip": 0, 
            "vectors": [ 
                ("v(c)", "v(c)", 1e-6), 
                ("i(vcc)", "i(vcc)", 1e-12), 
            ]
        },
        {	
            "file1": ("acp.raw", 0), 
            "file2": ("acpva.raw", 0), 
            "vectors": [ 
                ("v(c)", "v(c)", 1e-6), 
                ("i(vcc)", "i(vcc)", 1e-12), 
            ]
        },
        {	
            "file1": ("noisep.raw", 0), 
            "file2": ("noisepva.raw", 0), 
            "vectors": [ 
                ("onoise_spectrum", "onoise_spectrum", 1e-60), 
                ("onoise_q1", "onoise_n1", 1e-60), 
                ("onoise_q1_rc", "onoise_n1_rc", 1e-60), 
                ("onoise_q1_rb", "onoise_n1_rb", 1e-60), 
                ("onoise_q1_re", "onoise_n1_re", 1e-60), 
                ("onoise_q1_ic", "onoise_n1_ic", 1e-60), 
                ("onoise_q1_1overf", "onoise_n1_flicker", 1e-60), 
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
                ("v(c)", "v(c)", 1e-6, "global"), 
                ("i(vcc)", "i(vcc)", 1e-12, "global"), 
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
                ("v(c)", "v(c)", 1e-6, "global"), 
                ("i(vcc)", "i(vcc)", 1e-12, "global"), 
            ]
        },
        {	
            # NQS model is SPICE BJT uses approximation in time domain and exact expression 
            # in frequency domain. Since Verilog-A uses approximation for both we can expect 
            # the extra group delay to be close, but not equal up to a certain frequency. 
            # We simulate up to 4MHz and compare with 5ns tolerance. The expected value 
            # of the group delay is 20ns. 
            "file1": ("acnqs.raw", 0, "frequency"), 
            "file2": ("acnqsva.raw", 0, "frequency"), 
            "vectors": [ 
                ("tg", "tg", 1e-9), 
            ]
        },
    ]
}

def customize(dstl, config):
    # Load function
    lfunc = astlib.func_def(dstl.data["ast"]["load"], config["load_func"])
    # Scaling with m is done via local variable m. Remove scaling. 
    transform.remove_mfactor_scaling(lfunc, compiler.ccex("m"))
    