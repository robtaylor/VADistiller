# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast
from pprint import pprint
import copy

from . import astlib, transform, compiler, evaluate
from .astlib import ReverseSearcher, Hierarchy, Placement

class NoiseMixin:
    def _white_noise_statement(self, contrib_ref, expr, name):
        """
        Prepares a white noise contribution.

        *contrib_ref* is the contribution reference. 
        *expr* is the PSD of the white noise. 
        *name* is the contribution name. 
        """
        return c_ast.Assignment("<+", 
            copy.deepcopy(contrib_ref), 
            c_ast.FuncCall(
                c_ast.ID("white_noise"), c_ast.ExprList([
                    copy.deepcopy(expr), 
                    c_ast.Constant("string", "\""+name+"\"")
                ])
            )
        )

    def _flicker_noise_statement(self, contrib_ref, expr, nexp, name):
        """
        Prepare a flicker noise contribution. 

        *contrib_ref* is the contribution reference. 
        *expr* is the PSD of the noise at f=1. 
        *nexp* is the frequency exponent. 
        *name* is the contribution name. 
        """
        return c_ast.Assignment("<+", 
            copy.deepcopy(contrib_ref), 
            c_ast.FuncCall(
                c_ast.ID("flicker_noise"), c_ast.ExprList([
                    copy.deepcopy(expr), 
                    copy.deepcopy(nexp), 
                    c_ast.Constant("string", "\""+name+"\"")
                ])
            )
        )

    def _get_noise_arrays(self, ast):
        """
        Find first call to 
        * NevalSrc 
        * NevalSrcInstanceTemp
        
        Return noise density array and log noise density array 
        variable names. 
        """
        node, placement, _ = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.FuncCall) and 
            isinstance(node.name, c_ast.ID) and 
            (
                node.name.name == "NevalSrc" or 
                node.name.name == "NevalSrcInstanceTemp"
            )
        )

        dens_var = node.args.exprs[0].expr.name.name
        log_dens_var = node.args.exprs[1].expr.name.name

        return dens_var, log_dens_var

    def _replace_f_with_one(self, ast, in_data_var):
        pat = compiler.ccex(in_data_var+"->freq")
        # Remove scaling with f (assume f=1)
        transform.remove_mfactor_scaling(ast, pat)
        pat = compiler.ccex("1")
        # Just in case replace remaining occurences of f with 1
        for n, p, _ in Hierarchy(ast).matches(node=pat):
            p.replace(c_ast.Constant("int", "1"))

    def _f_pow_exp(self, ast, in_data_var):
        nexp = None
        pat = compiler.ccex("pow("+in_data_var+"->freq, _)")
        for n, p, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            nexp = n.args.exprs[1]
        # Remove scaling with f (assume f=1)
        if nexp is not None:
            transform.remove_mfactor_scaling(ast, pat, wildcard="_")
        # Just in case replace remaining occurences of f with 1
        for n, p, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            p.replace(c_ast.Constant("int", "1"))
        return nexp

    def process_noise(self, tag="noise"):
        if self.debug>0:
            print("Processing device noise")

        # Setup function
        ast = self.data["ast"][tag]
        noise_func = astlib.func_def(ast, self.cfg["noise_func"])
        if noise_func is None:
            raise Exception("Noise function not found")

        in_mode = noise_func.decl.type.args.params[0].name
        in_operation = noise_func.decl.type.args.params[1].name
        in_model_var = noise_func.decl.type.args.params[2].name
        in_ckt_var = noise_func.decl.type.args.params[3].name
        in_data_var = noise_func.decl.type.args.params[4].name
        in_ondens_var = noise_func.decl.type.args.params[5].name

        # Initial if folding
        transform.fold_ifs(noise_func, self.cfg["initial_if_folding"], None)

        # Find static char* _[_] = {}
        # Extract noise source names, remove leading . and _, rename 1overf to flicker
        # Number of noise sources is the index of "" string

        # Eliminate loops
        model_var = transform.eliminate_model_loop(noise_func, in_model_var)
        instance_var = transform.eliminate_instance_loop(noise_func, model_var)

        if self.debug>0:
            print("  Circuit pointer is", in_ckt_var)
            print("  Model pointer is", model_var)
            print("  Instance pointer is", instance_var)

        # Eliminate multiplier
        self._mfactor_reduction(instance_var, noise_func)

        # Assume ignored parameters are not given, remove assignments to them
        transform.ignored_parameter_reduction(noise_func, self.data["iptab"], self.data["mptab"], instance_var, model_var)

        # Process local declarations
        self._process_local_declarations(noise_func, "noise")

        # Find switch(operation)
        sw, p, _ = Hierarchy(noise_func).first(
            lambda node: isinstance(node, c_ast.Switch) and
            isinstance(node.cond, c_ast.ID) and
            node.cond.name == in_operation
        )

        # Find case N_DENS
        for c in sw.stmt:
            if (
                isinstance(c, c_ast.Case) and
                isinstance(c.expr, c_ast.Constant) and
                evaluate.eval_const(c.expr) == self.code2pflag["N_CALC"] and
                isinstance(c.stmts[-1], c_ast.Break)
            ):
                p.replace(c_ast.Compound(c.stmts[:-1]))
                break

        # Find switch(mode)
        sw, p, _ = Hierarchy(noise_func).first(
            lambda node: isinstance(node, c_ast.Switch) and
            isinstance(node.cond, c_ast.ID) and
            node.cond.name == in_mode
        )

        # Find case N_DENS, replace switch with case N_DENS
        for c in sw.stmt:
            if (
                isinstance(c, c_ast.Case) and
                isinstance(c.expr, c_ast.Constant) and
                evaluate.eval_const(c.expr) == self.code2pflag["N_DENS"] and 
                isinstance(c.stmts[-1], c_ast.Break)
            ):
                p.replace(c_ast.Compound(c.stmts[:-1]))
                break
        
        # Find if with (data->delFreq == ) in condition and remove it. 
        # This removes noise integration code. 
        pat = compiler.ccex(in_data_var+"->delFreq == _")
        for node, placement, _ in Hierarchy(noise_func).matches(
            lambda node: isinstance(node, c_ast.If) and
            Hierarchy(node).exists(node=pat, wildcard="_")
        ):
            placement.replace(c_ast.EmptyStatement())

        # Find if with (data->prtSummary) as condition and remove it. 
        # This removes code that dumps noise. 
        pat = compiler.ccex(in_data_var+"->prtSummary")
        for node, placement, _ in Hierarchy(noise_func).matches(
            lambda node: isinstance(node, c_ast.If) and
            Hierarchy(node).exists(node=pat, wildcard="_")
        ):
            placement.replace(c_ast.EmptyStatement())

        # Find declaration static char *_[_]
        # This is the list of SPICE noise contribution names. 
        node, placement, _ = Hierarchy(noise_func).first(
            lambda node: isinstance(node, c_ast.Decl) and
            isinstance(node.type, c_ast.ArrayDecl) and
            isinstance(node.type.type, c_ast.PtrDecl) and
            isinstance(node.type.type.type, c_ast.TypeDecl) and
            isinstance(node.type.type.type.type, c_ast.IdentifierType) and
            node.type.type.type.type.names == [ "char" ]
        )

        # Extract SPICE noise contribution names from array initialization
        noise_source_names = []
        for const in node.init.exprs:
            name = evaluate.eval_const(const)
            # If we reach an empty string, the table end is reached
            if len(name)==0:
                break
            # Remove leading underscore and dot
            if name[0] in "._":
                name = name[1:]
            # Rename 1overf to flicker
            name = name.replace("1overf", "flicker")
            # Add to teh list of contribution names
            noise_source_names.append(name)
        
        # Eliminate declaration of contribution names array
        placement.replace(c_ast.EmptyStatement())

        # Find first call to NevalSrc, 
        # extract noise density array and log noise density array name
        dens_var, log_dens_var = self._get_noise_arrays(noise_func)
        
        if self.debug>0:
            print("  Noise density array:", dens_var)
            print("  Log noise density array:", log_dens_var)

        # Remove all assignments to log_dens_var as we need only noise density. 
        for node, placement, _ in Hierarchy(noise_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
            Hierarchy(node.lvalue).exists(
                lambda node: isinstance(node, c_ast.ID) and
                node.name == log_dens_var
            )
        ):
            placement.replace(c_ast.EmptyStatement())
        
        # Eliminate all assignments dens_var[n] where n>=num_srcs
        pat = compiler.ccex(dens_var+"[_] = _")
        for node, placement, _ in Hierarchy(noise_func).matches(node = pat, wildcard="_"):
            if (
                isinstance(node.lvalue, c_ast.ArrayRef) and 
                evaluate.eval_const(node.lvalue.subscript) >= len(noise_source_names)
            ):
                placement.replace(c_ast.EmptyStatement())


        # Eliminate assignments to output noise density
        for node, placement, _ in Hierarchy(noise_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
            Hierarchy(node.lvalue).exists(
                lambda node: isinstance(node, c_ast.ID) and 
                node.name == in_ondens_var
            )
        ):
            placement.replace(c_ast.EmptyStatement())

        # Collect density arrays again 
        # (they may have been renamed by local declaration processing)
        dens_var, log_dens_var = self._get_noise_arrays(noise_func)

        # Prepare local variables for merged source PSD and exponent
        # Store in dictionary with source name as key holding a list with
        # - contrib ref AST (None for now)
        # - PSD local variable name
        # - exponent local variable name
        merged_sources = {}
        if "merge_noise" in self.cfg:
            for merged_name, merged_type in self.cfg["merge_noise"].items():
                # PSD local variable name
                psd_var = merged_name+"_psd"
                # Register it
                key = self._c_add("noise", psd_var, { "type": "double", "init": "0" }, with_index=True)
                psd_var = self._va_add("noise", key)

                if merged_type=="flicker":
                    # Exponent local variable name
                    exp_var = merged_name+"_exp"
                    # Register it
                    key = self._c_add("noise", exp_var, { "type": "double", "init": "1" }, with_index=True)
                    exp_var = self._va_add("noise", key)
                else:
                    # No exponent variable
                    exp_var = None
                
                # Build flicker noise entry
                merged_sources[merged_name] = [ None, psd_var, exp_var ]

        # Collect expressions, dump noise contributions
        # Find flicker noise sources (ones with N_GAIN for 4th NevalSrc argument)
        # NevalSrc() calls for flicker noise are removed. 
        flicker_contribs = {}
        for node, placement, _ in Hierarchy(noise_func).matches(
            lambda node: isinstance(node, c_ast.FuncCall) and 
            isinstance(node.name, c_ast.ID) and 
            ( 
                node.name.name == "NevalSrc" or
                node.name.name == "NevalSrcInstanceTemp"
            )
        ):
            # Index
            ndx = evaluate.eval_const(node.args.exprs[0].expr.subscript)
            # Collect nodes
            n1 = node.args.exprs[4].field.name
            n2 = node.args.exprs[5].field.name
            # Construct contribution reference as C AST function call I(a,b)
            contrib_ref = c_ast.FuncCall(c_ast.ID("I"), c_ast.ExprList([
                c_ast.ID(self.data["node_field_to_va"][n1]), 
                c_ast.ID(self.data["node_field_to_va"][n2])
            ]))
            # Get exprression for noise density (not used for flicker noise)
            expr_param = node.args.exprs[6]
            # Get instance temperature expression
            if node.name.name == "NevalSrcInstanceTemp":
                expr_param2 = node.args.exprs[7]
            else:
                expr_param2 = None
            # Handle noise types
            if evaluate.eval_const(node.args.exprs[3]) == self.code2pflag["THERMNOISE"]:
                # Thermal noise
                # Contruct temperature expression
                if expr_param2 is not None:
                    # In case of NevalSrcInstanceTemp() add instance temperature expression
                    # to circuit temperature
                    texpr =  c_ast.BinaryOp("+", 
                        c_ast.ID("$temperature"), 
                        expr_param2
                    )
                else:
                    # For ordinary NevalSrc() use circuit temperature
                    texpr = c_ast.ID("$temperature")
                # Construct 4 k T expr_param
                expr = c_ast.BinaryOp("*", c_ast.Constant("int", "4"), 
                    c_ast.BinaryOp(
                        "*", c_ast.ID("VACONSTboltz"), c_ast.BinaryOp("*", 
                            texpr, 
                            expr_param
                        )
                    )
                )
                
                if self.debug>0:
                    print("  Thermal noise:", noise_source_names[ndx])
                    print("    ", compiler.dump_c(expr))

                nsrcname = noise_source_names[ndx]

                # Check if we need to rename this source
                # This means the two reference nodes and the name must match the pattern. 
                renamed = False
                macro = None
                newname = None
                if "rename_noise" in self.cfg:
                    ex = contrib_ref.args.exprs
                    key = contrib_ref.name.name, ex[0].name, ex[1].name if len(ex)>1 else None, nsrcname
                    newname, macro = self.cfg["rename_noise"].get(key, (None, None))
                    if newname is not None:
                        renamed = True
                        
                if not renamed and "merge_noise" in self.cfg and nsrcname in self.cfg["merge_noise"]:
                    # Merging takes place only if the source was not renamed
                    merge_type = self.cfg["merge_noise"][nsrcname]
                    # Check type compatibility
                    if merge_type!="white":
                        print(compiler.dump_c(node))
                        raise Exception("Attempt to merge white noise into a flicker noise source.")
                    
                    # Store reference or check it
                    nref, psd, ex = merged_sources[nsrcname]
                    if nref is None:
                        merged_sources[nsrcname][0] = contrib_ref
                    elif not astlib.compare_nodes(contrib_ref, merged_sources[nsrcname][0]):
                        print(compiler.dump_c(node))
                        raise Exception("Incompatible noise contribution reference. Cannot merge.")
                    
                    # Assign to PSD variable
                    _, psd_var, _ = merged_sources[nsrcname]
                    placement.replace(
                        c_ast.Compound([
                            c_ast.Assignment("=", c_ast.ID(psd_var), expr), 
                        ])
                    )
                else:
                    # If macro is not None this is conditional renaming, prepare 
                    # original contribution
                    if macro is not None:
                        original_core_statement = self._white_noise_statement(contrib_ref, expr, nsrcname)
                    
                    if renamed:
                        nsrcname = newname
                    
                    core_statement = self._white_noise_statement(contrib_ref, expr, nsrcname)
                    
                    if macro:
                        placement.replace(                            c_ast.Compound([
                                compiler.ccex('VA_LITERAL_OUTPUT("'+'`ifdef '+macro+'")'), 
                                core_statement, 
                                compiler.ccex('VA_LITERAL_OUTPUT("`else")'), 
                                original_core_statement, 
                                compiler.ccex('VA_LITERAL_OUTPUT("`endif")'), 
                            ])
                        )
                    else:
                        placement.replace(core_statement)

            elif evaluate.eval_const(node.args.exprs[3]) == self.code2pflag["SHOTNOISE"]:
                # Shot noise
                # Construct 2 q expr_param
                expr = c_ast.BinaryOp("*", c_ast.Constant("int", "2"), 
                    c_ast.BinaryOp(
                        "*", c_ast.ID("VACONSTcharge"), 
                        expr_param
                    )
                )

                if self.debug>0:
                    print("  Shot noise:", noise_source_names[ndx])
                    print("    ", compiler.dump_c(expr))

                nsrcname = noise_source_names[ndx]

                # Check if we need to rename this source
                # This means the two reference nodes and the name must match the pattern. 
                renamed = False
                macro = None
                newname = None
                if "rename_noise" in self.cfg:
                    ex = contrib_ref.args.exprs
                    key = contrib_ref.name.name, ex[0].name, ex[1].name if len(ex)>1 else None, nsrcname
                    newname, macro = self.cfg["rename_noise"].get(key, (None, None))
                    if newname is not None:
                        renamed = True

                if not renamed and "merge_noise" in self.cfg and nsrcname in self.cfg["merge_noise"]:
                    # Merging takes place only if the source was not renamed
                    merge_type = self.cfg["merge_noise"][nsrcname]
                    # Check type compatibility
                    if merge_type!="white":
                        print(compiler.dump_c(node))
                        raise Exception("Attempt to merge white noise into a flicker noise source.")
                    
                    # Store reference or check it
                    nref, psd, ex = merged_sources[nsrcname]
                    if nref is None:
                        merged_sources[nsrcname][0] = contrib_ref
                    elif not astlib.compare_nodes(contrib_ref, merged_sources[nsrcname][0]):
                        print(compiler.dump_c(node))
                        raise Exception("Incompatible noise contribution reference. Cannot merge.")
                    
                    # Assign to PSD variable
                    _, psd_var, _ = merged_sources[nsrcname]
                    placement.replace(
                        c_ast.Compound([
                            c_ast.Assignment("=", c_ast.ID(psd_var), expr), 
                        ])
                    )
                else:
                    # If macro is not None this is conditional renaming, prepare 
                    # original contribution
                    if macro is not None:
                        original_core_statement = self._white_noise_statement(contrib_ref, expr, nsrcname)
                    
                    if renamed:
                        nsrcname = newname
                    
                    core_statement = self._white_noise_statement(contrib_ref, expr, nsrcname)
                    
                    if macro:
                        placement.replace(                            c_ast.Compound([
                                compiler.ccex('VA_LITERAL_OUTPUT("'+'`ifdef '+macro+'")'), 
                                core_statement, 
                                compiler.ccex('VA_LITERAL_OUTPUT("`else")'), 
                                original_core_statement, 
                                compiler.ccex('VA_LITERAL_OUTPUT("`endif")'), 
                            ])
                        )
                    else:
                        placement.replace(core_statement)
            else:
                # Flicker noise
                # Store noise output reference (i.e. I(a, b))
                flicker_contribs[ndx] = contrib_ref
                # Remove noise evaluation call
                placement.replace(c_ast.EmptyStatement())
        
        # transform.case_to_if(noise_func)
        
        # Find flicker noise computations, i.e. 
        # assignments of the form: dens_var[some_index] *= ...
        pat = compiler.ccex(dens_var + "[_] *= _")
        for node, placement, _ in Hierarchy(noise_func).matches(node=pat, wildcard="_"):
            # Remove first occurence of 1/f
            ok = False
            nexp = None
            if not ok:
                # Look for _/f where f is in_data_var->freq
                pat1 = compiler.ccex("_ / " + in_data_var+"->freq")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace f with 1
                    p1.replace(n1.left)
                    nexp = c_ast.Constant("double", "1")
                    ok = True
            if not ok:
                # Look for _/(f*_*_*_) where f is in_data_var->freq
                pat1 = compiler.ccex("_ / (" + in_data_var+"->freq * _ * _ * _)")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace f with 1
                    self._replace_f_with_one(n1, in_data_var)
                    nexp = c_ast.Constant("double", "1")
                    ok = True
            if not ok:
                # Look for _/(f*_*_* *_) where f is in_data_var->freq
                pat1 = compiler.ccex("_ / (" + in_data_var+"->freq * _ * _ * _ * _)")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace f with 1
                    self._replace_f_with_one(n1, in_data_var)
                    nexp = c_ast.Constant("double", "1")
                    ok = True
            if not ok:
                # Look for something/(pow(f,_)*_*_*_) where f is in_data_var->freq
                pat1 = compiler.ccex("_ / (pow(" + in_data_var+"->freq, _) * _ * _ * _)")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace f with 1, extract exponent
                    nexp = self._f_pow_exp(n1, in_data_var)
                    ok = True
            if not ok:
                # Look for something1 / (something2 * pow(f, something3))
                pat1 = compiler.ccex("_ / ( _ * pow(" + in_data_var+"->freq, _))")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace with something1/something2
                    p1.replace(
                        c_ast.BinaryOp("/", 
                            n1.left, 
                            n1.right.left
                        )
                    )
                    # Store something3 as noise exponent
                    nexp = n1.right.right.args.exprs[1]
                    ok = True
            if not ok:
                # Look for something1 / pow(f, something2)
                pat1 = compiler.ccex("_ / pow(" + in_data_var+"->freq, _)")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Found it, replace with something1
                    p1.replace(n1.left)
                    # Store something2 as noise exponent
                    nexp = n1.right.args.exprs[1]
                    ok = True
            if not ok:
                # Look for a*b / (f*d)
                pat1 = compiler.ccex("_*_/("+in_data_var+"->freq"+"*_)")
                n1, p1, _ = Hierarchy(node).first(node=pat1, wildcard="_")
                if n1 is not None:
                    # Constant, remove f
                    n1.right = n1.right.right
                    # Exponent is 1
                    nexp = c_ast.Constant("double", "1")
                    ok = True
            if nexp is None:
                print(compiler.dump_c(node))
                raise Exception("Don't know how to handle flicker noise.")

            # Extract flicker noise contribution index
            ndx = evaluate.eval_const(node.lvalue.subscript)
            # Extract RHS of flicker noise density assignment
            expr = node.rvalue

            if self.debug>0:
                print("  Flicker noise:", noise_source_names[ndx])
                print("    value:", compiler.dump_c(expr))
                print("    exp:", compiler.dump_c(nexp))
            
            nsrcname = noise_source_names[ndx]

            # Check if we need to rename this source
            # This means the two reference nodes and the name must match the pattern. 
            renamed = False
            macro = None
            newname = None
            if "rename_noise" in self.cfg:
                ex = contrib_ref.args.exprs
                key = contrib_ref.name.name, ex[0].name, ex[1].name if len(ex)>1 else None, nsrcname
                newname, macro = self.cfg["rename_noise"].get(key, (None, None))
                if newname is not None:
                    renamed = True

            if not renamed and "merge_noise" in self.cfg and nsrcname in self.cfg["merge_noise"]:
                # Merging takes place only if the source was not renamed
                merge_type = self.cfg["merge_noise"][nsrcname]
                # Check type compatibility
                if merge_type!="flicker":
                    print(compiler.dump_c(node))
                    raise Exception("Attempt to merge flicker noise into a white noise source.")
                
                # Store reference or check it
                nref, psd, ex = merged_sources[nsrcname]
                if nref is None:
                    merged_sources[nsrcname][0] = flicker_contribs[ndx]
                elif not astlib.compare_nodes(flicker_contribs[ndx], merged_sources[nsrcname][0]):
                    print(compiler.dump_c(node))
                    raise Exception("Incompatible noise contribution reference. Cannot merge.")
                
                # Assign to PSD and exponent variable
                _, psd_var, exp_var = merged_sources[nsrcname]
                placement.replace(
                    c_ast.Compound([
                        c_ast.Assignment("=", c_ast.ID(psd_var), expr), 
                        c_ast.Assignment("=", c_ast.ID(exp_var), nexp)
                    ])
                )
            else:
                # If macro is not None this is conditional renaming, prepare 
                # original contribution
                if macro is not None:
                    original_core_statement = self._flicker_noise_statement(flicker_contribs[ndx], expr, nexp, nsrcname)
                
                if renamed:
                    nsrcname = newname
                
                core_statement = self._flicker_noise_statement(flicker_contribs[ndx], expr, nexp, nsrcname)
                
                if macro:
                    placement.replace(                            c_ast.Compound([
                            compiler.ccex('VA_LITERAL_OUTPUT("'+'`ifdef '+macro+'")'), 
                            core_statement, 
                            compiler.ccex('VA_LITERAL_OUTPUT("`else")'), 
                            original_core_statement, 
                            compiler.ccex('VA_LITERAL_OUTPUT("`endif")'), 
                        ])
                    )
                else:
                    placement.replace(core_statement)
                
        # Translate output
        self._process_messages(noise_func)
        
        # Translate ckt members to $simparam
        self._translate_ckt_simparam(noise_func, in_ckt_var, "lconst")

        # Process ignored local variables
        self._ignore_locals("noise", noise_func)

        # Remove unused locals
        self._unused_locals("noise", noise_func)
        
        # Remove assignments to non-existent fields
        transform.nonexistent_field_reduction(noise_func, self.cname["inst"], self.cname["mod"], instance_var, model_var)

        # Translate variables
        xlat = self._variable_translator()
        transform.StructRefTranslator(
            { model_var: "model", instance_var: "instance", in_ckt_var: "circuit" }, 
            xlat
        )(noise_func)

        # Translate states from state vector
        self._translate_states(noise_func, in_ckt_var, instance_var)

        # Check if labels are reachable
        self._check_label_reachability(noise_func)

        if self.has_goto(noise_func):
            print(compiler.dump_c(noise_func))
            raise Exception("Unhandled goto found in noise function.")
        
        # Cleanup
        self._remove_labels(noise_func)
        self._cleanup_statements(noise_func)

        # If first statement is 
        #   if (_) continue;
        # replace with 
        #   if (!_) rest of the block;
        # This converts 
        #   if (!noisy) contunue; 
        #   block;
        # into 
        #   if (noisy) block;
        if (
            isinstance(noise_func.body, c_ast.Compound) and 
            isinstance(noise_func.body.block_items[0], c_ast.If) and 
            (
                isinstance(noise_func.body.block_items[0].iftrue, c_ast.Continue) or
                isinstance(noise_func.body.block_items[0].iftrue, c_ast.Return)
            )
        ):
            blk = c_ast.Compound(noise_func.body.block_items[1:])
            ifstmt = noise_func.body.block_items[0]
            noise_func.body.block_items = [ifstmt]
            ifstmt.cond = evaluate.remove_inv_seq(c_ast.UnaryOp("!", ifstmt.cond))
            ifstmt.iftrue = blk

        # Add merged noise source contributions
        for nsname, (nsref, psd_var, psd_exp) in merged_sources.items():
            nstype = self.cfg["merge_noise"][nsname]
            if nstype=="flicker":
                noise_func.body.block_items.append(
                    self._flicker_noise_statement(nsref, c_ast.ID(psd_var), c_ast.ID(exp_var), nsname)
                )
            elif nstype=="white":
                noise_func.body.block_items.append(
                    self._white_noise_statement(nsref, c_ast.ID(psd_var), nsname)
                )

        if self.cfg.get("output_preprocessed_code", False):
            print(compiler.dump_c(noise_func))
        
        # 1/0