# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import pycparser
from pycparser import c_ast
from pprint import pformat
from textwrap import indent

from . import astlib, compiler, evaluate

# Code that extracts the values of parameter flags from the source code
paramFlagExtractorCode = """
    #include "ifsim.h"
    #include "iferrmsg.h"
    #include "cktdefs.h"
    #include "noisedef.h"

    unsigned int codeMacroIF_FLAG           = IF_FLAG;
    unsigned int codeMacroIF_INTEGER        = IF_INTEGER;
    unsigned int codeMacroIF_REAL           = IF_REAL;
    unsigned int codeMacroIF_COMPLEX        = IF_COMPLEX;
    unsigned int codeMacroIF_NODE           = IF_NODE;
    unsigned int codeMacroIF_STRING         = IF_STRING;
    unsigned int codeMacroIF_INSTANCE       = IF_INSTANCE;
    unsigned int codeMacroIF_PARSETREE      = IF_PARSETREE;
    unsigned int codeMacroIF_SELECT         = IF_SELECT;
    unsigned int codeMacroIF_VSELECT        = IF_VSELECT;
    unsigned int codeMacroIF_VECTOR         = IF_VECTOR;
    unsigned int codeMacroIF_REQUIRED       = IF_REQUIRED;
    unsigned int codeMacroIF_VARTYPES       = IF_VARTYPES; 
    unsigned int codeMacroIF_SET            = IF_SET;
    unsigned int codeMacroIF_ASK            = IF_ASK;
    unsigned int codeMacroIF_REDUNDANT      = IF_REDUNDANT;
    unsigned int codeMacroIF_PRINCIPAL      = IF_PRINCIPAL;
    unsigned int codeMacroIF_AC             = IF_AC;       
    unsigned int codeMacroIF_ACONLY         = IF_AC_ONLY;  
    unsigned int codeMacroIF_NOISE          = IF_NOISE;    
    unsigned int codeMacroIF_NONSENSE       = IF_NONSENSE; 
    unsigned int codeMacroIF_SETQUERY       = IF_SETQUERY; 
    unsigned int codeMacroIF_ORQUERY        = IF_ORQUERY;  
    unsigned int codeMacroIF_CHKQUERY       = IF_CHKQUERY; 
    unsigned int codeMacroIF_UNINTERESTING  = IF_UNINTERESTING;
    unsigned int codeMacroIF_ALL_REDUNDANT  = IF_ALL_REDUNDANT;
    
    unsigned int codeMacroOK                = OK;

    unsigned int codeMacroMODEINITSMSIG     = MODEINITSMSIG;
    unsigned int codeMacroMODEINITTRAN      = MODEINITTRAN;
    unsigned int codeMacroMODEINITPRED      = MODEINITPRED;
    unsigned int codeMacroMODEINITJCT       = MODEINITJCT;
	unsigned int codeMacroMODEINITFIX       = MODEINITFIX;
    unsigned int codeMacroMODETRAN          = MODETRAN;
    unsigned int codeMacroMODETRANOP        = MODETRANOP;
    unsigned int codeMacroMODEUIC           = MODEUIC;

    unsigned int codeMacroERR_WARNING       = ERR_WARNING;
    unsigned int codeMacroERR_FATAL         = ERR_FATAL; 
    unsigned int codeMacroERR_PANIC         = ERR_PANIC; 
    unsigned int codeMacroERR_INFO          = ERR_INFO; 

    unsigned int codeMacroN_CALC            = N_CALC; 
    unsigned int codeMacroN_DENS            = N_DENS; 
    unsigned int codeMacroN_GAIN			= N_GAIN;
    unsigned int codeMacroTHERMNOISE		= THERMNOISE;
    unsigned int codeMacroSHOTNOISE	        = SHOTNOISE;
    unsigned int codeMacroN_GAIN            = N_GAIN;
    
    unsigned int codeMacroDOING_TRAN        = DOING_TRAN;
"""

# Standard SPICE constants that need to be computed 
# Put them in a dummy file. preprocess, parse, and extract code
# Taken from main.c
constants_code ="""
#include "const.h"

void main() {
    double CONSTroot2     = sqrt(2.0);
    double CONSTvt0       = CONSTboltz * (27 + CONSTCtoK) / CHARGE;
    double CONSTKoverQ    = CONSTboltz / CHARGE;
    double CONSTe         = exp(1.0);
    double VACONSTcharge  = CHARGE;
    double VACONSTboltz   = CONSTboltz;
}
"""

# Mixin class for VADistiller so that its sources can be split
# across multiple files. 
class BasicsMixin:
    def _prepare_basics(self):
        """
        Private method that extracts parameter flags and constant
        definitions from C code. 
        """
        if self.debug:
            print("Preparing model basics")

        # Prepare parser
        parser = pycparser.c_parser.CParser()
        
        # Preprocess parameter flags extraction code
        ppfile = self.preprocess(string=paramFlagExtractorCode)
        # Parse it
        ast = parser.parse(ppfile, filename='<none>')
        
        # Extract declarations of variables whose name begins with codeMacro
        prefix = "codeMacro"
        for node in ast:
            if isinstance(node, c_ast.Decl) and node.name is not None:
                if node.name.startswith(prefix):
                    flag_name = node.name[len(prefix):]
                    flag_value = evaluate.eval_const(node.init)
                    self.code2pflag[flag_name] = flag_value

        if self.debug>0:
            print("Parameter flag values")
            print(indent(pformat(self.code2pflag), " "*4))

        # Extract constants definition code
        ppfile = self.preprocess(string=constants_code)
        ast = parser.parse(ppfile, filename='<none>')
        # Get main body
        blk = astlib.func_def(ast, "main").body
        self.data["constants_code"] = blk

        # Register global constants
        for c in [
            "CONSTroot2", 
            "CONSTvt0", 
            "CONSTKoverQ", 
            "CONSTe", 
            "VACONSTcharge", 
            "VACONSTboltz"
        ]:
            self._c_add("const", c, { "type": "double", "verbatim": None })
        
        if self.debug>0:
            print("Constants initialization code")
            print(compiler.dump_c(blk, 2))
        
