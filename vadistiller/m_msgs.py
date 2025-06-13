# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast
from pprint import pprint
from . import astlib, evaluate
from .compiler import ccex, ccblk, dump_c
from .astlib import Hierarchy, Placement

import re 

class MessagesMixin:
    def _process_messages(self, ast):
        # Find all calls of the form (*(SPfrontEnd->IFerror))(_, _, _) calls (SPICE3)
        # Change them to SPfrontEnd->IFerrorf(), 
        # remove "%s: " from second argument
        # remove third argument
        pat = ccex("(*(SPfrontEnd->IFerror))(_, _, _)")
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: astlib.compare_nodes(node, pat, wildcard="_")
        ):
            node.name = node.name.expr
            node.name.field.name = "IFerrorf"
            node.args.exprs = node.args.exprs[:-1]
            if (
                isinstance(node.args.exprs[1], c_ast.Constant) and
                node.args.exprs[1].type == "string"
            ):  
                if "%s: " not in node.args.exprs[1].value:
                    print(dump_c(node))
                    raise Exception(str(node.coord)+" : cannot handle iferror() call")
                node.args.exprs[1].value = node.args.exprs[1].value.replace("%s: ", "")
            else:
                print(dump_c(node))
                raise Exception(str(node.coord)+" : cannot handle iferror() call")
        
        # Process all SPfrontEnd->IFerrorf() calls (NGSpice)
        astpat = ccex("SPfrontEnd->IFerrorf")
        for node, placement, h in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.FuncCall) and
            astlib.compare_nodes(node.name, astpat, wildcard="_")
        ):
            nf = node
            
            # Extract severity
            severity = evaluate.eval_const(nf.args.exprs[0])

            # Replace with VA function
            if severity & self.code2pflag["ERR_FATAL"]:
                name = "$fatal"
            elif severity & self.code2pflag["ERR_PANIC"]:
                name = "$fatal"
            elif severity & self.code2pflag["ERR_WARNING"]:
                name = "$warning"
            elif severity & self.code2pflag["ERR_INFO"]:
                name = "$info"
            else:
                print(dump_c(nf))
                raise Exception(str(node.coord)+" : unknown severity level")
                
            # Remove severity
            args = nf.args.exprs[1:]

            # Get format string            
            fstr = evaluate.eval_const(args[0])

            # Handle %s parts of format string
            ok = False
            if not ok:
                # BSIM error pattern
                # "[a-zA-Z0-9_]*: mosfet %s, model %s:"
                b3fmt = re.compile("^([a-zA-Z0-9_]*: mosfet %s, model %s:[ ]*)")
                if re.match(b3fmt, fstr):
                    # Remove matched part and first 2 args
                    fstr = re.sub(b3fmt, "", fstr)
                    args = [ c_ast.Constant("string", '"' + fstr +'"') ] + args[3:]
                    ok = True
            if not ok:
                # BSIM error pattern
                # "for %s in model %s$"
                b3fmt = re.compile(" for %s in model %s$")
                if re.search(b3fmt, fstr):
                    # Remove matched part and last 2 args
                    fstr = re.sub(b3fmt, "", fstr)
                    args = [ c_ast.Constant("string", '"' + fstr +'"') ] + args[1:-2]
                    ok = True
            if not ok:
                pat = "%s: "
                if fstr.startswith(pat):
                    fstr = fstr[len(pat):]
                    args = [ c_ast.Constant("string", '"' + fstr +'"') ] + args[2:]
                    ok = True
            if not ok:
                pat = "BJT model %s, "
                if fstr.startswith(pat):
                    fstr = fstr[len(pat):]
                    args = [c_ast.Constant("string", '"'+fstr+'"')] + args[2:]
                    ok = True
            
            if name=="$fatal":
                placement.replace(
                    c_ast.FuncCall(c_ast.ID("$fatal"), c_ast.ExprList([
						c_ast.Constant("int", "0"), 
						c_ast.ExprList(args), 
					]))
                )
            else:
                placement.replace(
                    c_ast.FuncCall(c_ast.ID(name), c_ast.ExprList(args))
                )

            
        # Process all printf calls
        # Remove leading 'Warning: ' (case independent match)
        #   convert to $warning
        # Remove trailing newline
        for node, placement, h in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.FuncCall) and
            isinstance(node.name, c_ast.ID) and 
            (node.name.name == "printf" or node.name.name == "fprintf")
        ):
            # For fprintf remove first argument
            if node.name.name == "fprintf":
                node.args.exprs = node.args.exprs[1:]

            # Extract format string
            fstr = node.args.exprs[0]
            if (
                not isinstance(fstr, c_ast.Constant) or
                not fstr.type == "string"
            ):
                continue
            fstr = evaluate.eval_const(fstr)
            
            # Remove trailing newline escape sequence
            if fstr.endswith("\\n"):
                fstr = fstr[:-2]

            # Remove leading "warning: " from format string
            pat_w = "warning: "
            if fstr.lower().startswith(pat_w):
                fstr = fstr[len(pat_w):]

            # Fix various warnings
            ok = False
            if not ok:
                pat_w = "%s: "
                if fstr.startswith(pat_w):
                    fstr = fstr[len(pat_w):]
                    elist = [c_ast.Constant("string", '"'+fstr+'"')]
                    if len(node.args.exprs)>2:
                        elist.extend(node.args.exprs[2:])
                    placement.replace(c_ast.FuncCall(
                        c_ast.ID("$warning"), c_ast.ExprList(elist)
                    ))
                    ok = True
            if not ok:
                for pat_w in ["of model %s ", "of resistor %s "]:
                    fpos = fstr.find(pat_w)
                    if fpos!=-1:
                        break    
                if fpos!=-1:
                    # Count format specifiers before %s
                    npre = fstr[:fpos].count("%")
                    fstr = fstr[:fpos] + fstr[(fpos+len(pat_w)):]
                    elist = [c_ast.Constant("string", '"'+fstr+'"')]
                    if npre>0:
                        elist.extend(node.args.exprs[1:(npre+1)])
                    if len(node.args.exprs) > 1 + npre + 1:
                        elist.extend(node.args.exprs[(npre+2):])
                    placement.replace(c_ast.FuncCall(
                        c_ast.ID("$warning"), c_ast.ExprList(elist)
                    ))
                    ok = True
            if not ok:
                # default behavior - format string and all arguments
                elist = [c_ast.Constant("string", '"'+fstr+'"')]
                if len(node.args.exprs)>1:
                    elist.extend(node.args.exprs[1:])
                placement.replace(c_ast.FuncCall(
                    c_ast.ID("$warning"), c_ast.ExprList(elist)
                ))
                ok = True