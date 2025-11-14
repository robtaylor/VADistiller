# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import copy
from pycparser import c_ast
from pprint import pprint

from . import astlib, transform, compiler, evaluate
from .astlib import Hierarchy, Placement

class ConstantChecker(astlib.NodeVisitor):
    """ 
    Checks if expression is a constant. *const_names* are 
    the only identifiers allowed. 

    See NodeVisitor class on how to invoke the translator. 
    """
    def __init__(self, const_names):
        self.const_names = const_names
        self.isconst = True

    def generic_visit(self, node, placement):
        if isinstance(node, c_ast.Constant):
            pass
        elif isinstance(node, c_ast.UnaryOp):
            pass
        elif isinstance(node, c_ast.BinaryOp):
            pass
        elif isinstance(node, c_ast.ID):
            if node.name in self.const_names:
                pass
            else:
                self.isconst = False
                self.abort()
        else:
            self.isconst = False
            self.abort()
    
    def __call__(self, ast):
        astlib.NodeVisitor.__call__(self, ast)
        return self.isconst

class LoadMixin:
    def _collect_node_pairs(self, weight4node):
        """
        Collects node pairs. Used for building linear residual contributions 
        of the form factor*V(a,b) and factor*V(a). 

        *weight4node* is a dictionary with node field for key and 
        Jacobian term factor for value. 

        Jacobian term factors can be constants or constant expressions. 

        Returns a dictionary where keys are pairs of the form
        * (nodep, noden) corresponding to weight*V(nodep, noden) terms
        * (nodep, None) corresponding to weight*V(nodep) terms
        
        The input dictionary *weight4node* is modified. Entries that 
        could not be converted into node pairs with constant weight are 
        left in the dictionary. The rest is removed. 

        The value is the pair's corresponding weight. 
        """
        # As factors are being collected, weight4node is being emptied. 

        # Pairs is a dictionary with (nodep, noden) pairs for key and
        # the corresponding factor for value. This removes +factor from 
        # the weight of nodep and -factor from the weight of noden. 
        # Pairs can also hold entries of the form (nodep, None) which remove 
        # factor from nodep. 
        # Pairs are formed until all weights in weight4node are exhausted. 
        pairs = {}
        # If there is anything left in weight4node process it
        while len(weight4node)>0:
            have_pair = True
            # Find maximal positive weight
            # maxp, maxpnode = max(zip(weight4node.values(), weight4node.keys()))
            # Ignore 2-tuples where first member is not a number
            maxp, maxpnode = max([(v, k) for v, k in zip(weight4node.values(), weight4node.keys()) if isinstance(v, int)])
            # If maximal weight is <=0, maxpnode is None
            if maxp<=0:
                maxpnode = None
            
            # Find minimal negative weight
            # minn, minnnode = min(zip(weight4node.values(), weight4node.keys()))
            # Ignore 2-tuples where first member is not a number
            minn, minnnode = min([(v, k) for v, k in zip(weight4node.values(), weight4node.keys()) if isinstance(v, int)])
            # If minimal weight is >=0, minnnode is None
            if minn>=0:
                minnnode = None
            
            # Have both maximal positive and minimal negative weight
            if maxpnode is not None and minnnode is not None:
                # Form a pair (maxpnode, minnnode) with weight -minn
                pairs[maxpnode, minnnode] = -minn
                # minnnode's factor is exhausted, delete entry
                del weight4node[minnnode]
                # Reduce maxpnode's factor by -minn (i.e. add minn)
                weight4node[maxpnode] += minn
                # If factor is now 0, delete extry
                if weight4node[maxpnode] == 0:
                    del weight4node[maxpnode]
            elif maxpnode is not None:
                # Have maxpnode, but no minnnode
                # Form a (maxpnode, None) pair with weight maxp
                pairs[maxpnode, None] = maxp
                # maxpnode's factor is now 0, delete entry
                del weight4node[maxpnode]
            elif minnnode is not None:
                # Have minnode, but no maxpnode
                # Form a (minnode, None) pair with weight minn
                pairs[minnnode, None] = minn
                # minnnode's factor becomes 0, delete entry
                del weight4node[minnnode]
            else:
                # No maxpnode, nor minnnode, nothing left to do
                have_pair = False

            # Purge nodes that have weight 0
            for kpurge in [k for k, v in weight4node.items() if isinstance(v, int) and v==0]:
                del weight4node[kpurge]
            
            # No more pairs
            if not have_pair:
                break
        
        return pairs

    def process_load(self, tag="load"):
        """
        *tag* .. tag given to device load file at load.  
        """
        if self.debug>0:
            print("Processing device evaluation and loading")

        # Load function
        ast = self.data["ast"][tag]
        load_func = astlib.func_def(ast, self.cfg["load_func"])
        if load_func is None:
            raise Exception("Load function not found")

        in_model_var = load_func.decl.type.args.params[0].name
        in_ckt_var = load_func.decl.type.args.params[1].name

        # Initial if folding
        transform.fold_ifs(load_func, self.cfg["initial_if_folding"], None)

        # Eliminate model and instance loops
        model_var = transform.eliminate_model_loop(load_func, in_model_var)
        instance_var = transform.eliminate_instance_loop(load_func, model_var)

        if self.debug>0:
            print("  Circuit pointer is", in_ckt_var)
            print("  Model pointer is", model_var)
            print("  Instance pointer is", instance_var)

        # Eliminate multiplier
        self._mfactor_reduction(instance_var, load_func)

        # Assume ignored parameters are not given, remove assignments to them
        transform.ignored_parameter_reduction(load_func, self.data["iptab"], self.data["mptab"], instance_var, model_var)

        # Fold ifs to remove sensitivity stuff and predictor stuff
        # Assume ignored parameters are not given
        xlat = {
            ("circuit", "CKTnoPredictor"): True, 
            ("circuit", "CKTsenInfo"): False, 
            "SenCond": False, 
        }
        svars = {
            in_ckt_var: "circuit", 
            instance_var: "instance", 
            model_var: "model", 
        }
        transform.fold_ifs(load_func, xlat, svars)

        # Add local variable indicating limiting was applied
        key = self._c_add("load", "limited", { "type": "int" }, with_index=True)
        limited_var = self._va_add("load", key)

        # Limiting initialization code
        xlat[("circuit", "CKTmode")] = self.code2pflag["MODEINITJCT"]

        # If off parameter is present, set it to False
        if (
            "off_parameter" in self.cfg and
            self.cfg["off_parameter"] is not None and 
            self.cfg["off_parameter"] in self.data["iname2index"]
        ):  
            ndx = self.data["iname2index"][self.cfg["off_parameter"]]
            field = self.data["iptab"][ndx]["memberName"]
            xlat[("instance", field)] = 0
        
        lim_init_code = None
        for node, placement, _ in Hierarchy(load_func).matches(
            lambda node: isinstance(node, c_ast.If)
        ):  
            p = transform.find_if_chain_active_branch(placement, xlat, svars)
            if p is not None:
                code = p.node()
                lim_init_code = code
                break
        
        print("  --------- limiting initialization code")
        if lim_init_code is not None:
            print("  "+compiler.dump_c(lim_init_code, 2))
        else:
            print("  -- NOT FOUND --")
        print("  ---------")
        
        # Model input code active when CKTmode has MODETRAN|MODEINITFIX and here->DEVoff=0
        xlat[("circuit", "CKTmode")] = self.code2pflag["MODETRAN"] | self.code2pflag["MODEINITFIX"]
        input_code = None
        for node, placement, _ in Hierarchy(load_func).matches(
            lambda node: isinstance(node, c_ast.If)
        ):  
            p = transform.find_if_chain_active_branch(placement, xlat, svars)
            # Not found !!!!
            if p is not None:
                code = p.node()
                input_code = code
                placement.replace(
                    c_ast.Compound([
                        c_ast.Assignment("=", c_ast.ID(limited_var), c_ast.Constant("int", "0")), 
                        c_ast.ID("PLACEHOLDER_INPUT_BEFORE"), 
                        input_code, 
                        c_ast.ID("PLACEHOLDER_INPUT_AFTER"), 
                    ])
                )
                break
        
        print("  --------- model input code")
        if input_code is not None:
            print("  "+compiler.dump_c(input_code, 2))
        else:
            print("  -- NOT FOUND --")
        print("  ---------")

        # Change limit functions, collect check flags
        check_flags = []

        # DEVpnjlim and DEVlimitlog - last argument will be inout to signal
        # that limiting was applied. The information will be stored in 
        # limited_var. All traces of previously used variable will be removed. 
        for node, _, _ in Hierarchy(load_func).matches(
            lambda node: isinstance(node, c_ast.FuncCall) and 
            isinstance(node.name, c_ast.ID) and 
            node.name.name in [ "DEVpnjlim", "DEVlimitlog" ]
        ):
            check_flags.append(node.args.exprs[-1].expr.name)
            node.args.exprs[-1] = c_ast.ID(limited_var)
        
        # DEVfetlim, DEVlimvds - add last argument to signal that limiting was applied.
        # The informatiom will be stored in limited_var.
        for node, _, _ in Hierarchy(load_func).matches(
            lambda node: isinstance(node, c_ast.FuncCall) and 
            isinstance(node.name, c_ast.ID) and 
            node.name.name in [ "DEVfetlim", "DEVlimvds" ]
        ):
            node.args.exprs.append(c_ast.ID(limited_var))
        
        # Remove any sign of Check flags
        for name in set(check_flags):
            transform.eliminate_declarations(load_func, name)
            transform.eliminate_assignments(load_func, name)

            # Local variable name not translated to Verilog-A namespace 
            # because _process_local_declarations() has not been called yet. 
            # Therefore we have nothing to remove from C or Verilog-A namespaces. 
            
            # Look for a node with a cond attribute that uses a check flag for its value
            # This must be a while loop or and if. Remove it. 
            for node, placement, _ in Hierarchy(load_func).matches(
                lambda node: isinstance(node, c_ast.If) and 
                Hierarchy(Placement(node, "cond")).exists(
                    lambda node: isinstance(node, c_ast.ID) and 
                    node.name == name
                )
            ):
                placement.replace(c_ast.EmptyStatement())

        # Eliminate SenCond local variable
        transform.eliminate_declarations(load_func, "SenCond")
        transform.eliminate_assignments(load_func, "SenCond")
        
        # Process local declarations
        self._process_local_declarations(load_func, "load")
        
        # Isolate capacitance computation
        if self.cfg["tag_react_model"]:
            # Assume no capacitance computation
            capblk = None
            capblk_placement = None
            # Find first NIintegrate
            n1, p1, h1 = Hierarchy(load_func).first(
                node=compiler.ccex("_ = NIintegrate(_, _, _, _, _)"),
                wildcard="_"
            )
            if n1 is not None:
                # Go backward in history until you reach the last if statement 
                # that evaluates to true when mode is MODETRAN
                xlat1 = {
                    ("circuit", "CKTmode"): self.code2pflag["MODETRAN"]
                }
                for ph in reversed(h1):
                    nh = ph.node()
                    if isinstance(nh, c_ast.If):
                        cond = evaluate.eval_expr(nh.cond, xlat1, svars)
                        if cond is not None and cond:
                            # Found a candidate
                            capblk = nh
                            capblk_placement = ph
                        elif capblk is not None and cond is False:
                            # Have candidate, condition is false, done
                            break
            
            if capblk is not None:
                print("  --------- capacitance computation code")
                print("  "+compiler.dump_c(capblk, 2))
                print("  ---------")

                if capblk.iffalse is not None:
                    raise Exception("Capacitance computation code has an else block. Fix manually.")

                # Add placeholders before and after
                capblk_placement.replace(c_ast.Compound([
                    c_ast.ID("PLACEHOLDER_REACT_BEFORE"), 
                    capblk.iftrue, 
                    c_ast.ID("PLACEHOLDER_REACT_AFTER"), 
                ]))
        
        # Keep only ordinary transient analysis code
        xlat[("circuit", "CKTbypass")] = 0
        transform.fold_ifs(load_func, xlat, svars)

        # Translate variables
        xlat = self._variable_translator()
        transform.StructRefTranslator(
            { model_var: "model", instance_var: "instance", in_ckt_var: "circuit" }, 
            xlat
        )(load_func)

        # Not allowed to translate states yet, need to get state index from NIIntegrate

        # Translate VA names to numint_cddt keys
        if "numint_cddt" in self.cfg: 
            va2tup = { self._resolve_to_va(*k) : k for k in self.cfg["numint_cddt"].keys() }
        else:
            va2tup = {}
        
        # Find error = NIIntegrate(ckt, &geq, &ceq, cap, qcap_index)
        # qcap_index is the state index of charge, 
        # qcap_index+1 is the state index of current, 
        # geq is the computed equivalent conductance. 
        # Set geq to 0 because we don't want to pollute the resistive Jacobian. 
        error_vars=[]
        pat = compiler.ccex("_ = NIintegrate(_, &_, &_, _, _)")
        for node, placement, _ in Hierarchy(load_func).matches(
            node=pat, wildcard="_"
        ):
            # Error variable
            error_var = node.lvalue.name
            error_vars.append(error_var)

            # gcap - conductance variable
            gcap_var = node.rvalue.args.exprs[1].expr.name

            # ccap - current variable
            ccap_var = node.rvalue.args.exprs[2].expr.name

            # cap - capacitance variable
            if isinstance(node.rvalue.args.exprs[3], c_ast.ID):
                # ordinary variable, candidate for c ddt(v)
                cap_var = node.rvalue.args.exprs[3].name
            else:
                # not ordinary variable, will use ddt(q)
                cap_var = None

            # charge state index
            if isinstance(node.rvalue.args.exprs[4], c_ast.BinaryOp):
                # state+ndx
                q_ndx = evaluate.eval_const(node.rvalue.args.exprs[4].right)
            else:
                # state
                q_ndx = 0
            # current state index
            i_ndx = q_ndx+1

            # How should we handle NIintegrate()? 
            # cap var is not allowed to be a state variable, 
            # i.e. translated local variable or struct field assumed
            # TODO: make this more general if needed
            if (
                "numint_cddt" in self.cfg and
                cap_var in va2tup and
                va2tup[cap_var] in self.cfg["numint_cddt"]
            ): 
                # Voltage variable tuple
                volt_var_tup, scale_tup, unscale_tup, remove_current_assignment = self.cfg["numint_cddt"][va2tup[cap_var]]

                # Resolve to VA name
                volt_var = self._resolve_to_va(*volt_var_tup)
                if scale_tup is not None:
                    scale_var = self._resolve_to_va(*scale_tup)
                else:
                    scale_var is None
                if unscale_tup is not None:
                    unscale_var = self._resolve_to_va(*unscale_tup)
                else:
                    unscale_var is None
                
                # Handle as c ddt(v) - this is the way Meyer capacitances are handled
                # Remove assignments to current variable
                if remove_current_assignment:
                    transform.eliminate_assignments(load_func, ccap_var)

                # Charge state access pattern
                pat = c_ast.Assignment(
                    "=", 
                    self._make_state_access_ast(in_ckt_var, instance_var, q_ndx), 
                    c_ast.ID("_")
                )

                # Remove assignments to charge state
                for n1, p1, _ in Hierarchy(load_func).matches(node=pat, wildcard="_"):
                    p1.replace(c_ast.EmptyStatement())
                
                # Prepare ddt block
                if scale_var is not None:
                    ddt_expr = c_ast.FuncCall(c_ast.ID("ddt"), 
                        c_ast.ExprList([
                            c_ast.BinaryOp("*", 
                                c_ast.ID(scale_var), 
                                c_ast.ID(volt_var)
                            )
                        ])
                    )
                else:
                    ddt_expr = c_ast.FuncCall(c_ast.ID("ddt"), 
                        c_ast.ExprList([
                            c_ast.ID(volt_var)
                        ])
                    )
                
                if unscale_var is not None:
                    ddt_blk = c_ast.BinaryOp("/", 
                        ddt_expr, 
                        c_ast.ID(unscale_var)
                    )
                else:
                    ddt_blk = ddt_expr
                    
                blk = c_ast.Compound([
                    # gcap_var = 0;
                    compiler.ccex(gcap_var+" = 0"), 
                    # current = ddt(charge);
                    # Assign to ccap_var
                    c_ast.Assignment("=", 
                        c_ast.ID(ccap_var), 
                        c_ast.BinaryOp(
                            "*", 
                            c_ast.ID(cap_var), 
                            ddt_blk
                        )
                    ), 
                    # Assign to state (current)
                    c_ast.Assignment("=", 
                        self._make_state_access_ast(in_ckt_var, instance_var, i_ndx), 
                        c_ast.ID(ccap_var)
                    )
                ])
            else:
                # Handle as ddt(q)
                # Prepare block
                blk = c_ast.Compound([
                    # gcap_var = 0;
                    compiler.ccex(gcap_var+" = 0"), 
                    # current = ddt(charge);
                    c_ast.Assignment("=", 
                        self._make_state_access_ast(in_ckt_var, instance_var, i_ndx), 
                        c_ast.FuncCall(c_ast.ID("ddt"), 
                            c_ast.ExprList([self._make_state_access_ast(in_ckt_var, instance_var, q_ndx)])
                        )
                    ), 
                    c_ast.Assignment("=", 
                        c_ast.ID(ccap_var), 
                        self._make_state_access_ast(in_ckt_var, instance_var, i_ndx)
                    )
                ])

            # Remove NIintegrate()
            placement.replace(blk)

        # Remove 
        # - declaration of error variables 
        # - assignments to them
        # - corresponding namespace names
        # - ifs with error variable in condition
        for name in set(error_vars):
            transform.eliminate_declarations(load_func, name)
            transform.eliminate_assignments(load_func, name)

            # _process_local_declarations() was called
            # Remove from Verilog-A namespace, automatically removes it from C namespace
            self._va_remove(name)
            
            for node, placement, _ in Hierarchy(load_func).matches(
                lambda node: isinstance(node, c_ast.If) and 
                Hierarchy(Placement(node, "cond")).exists(
                    lambda node: isinstance(node, c_ast.ID) and 
                    node.name == name
                )
            ):
                placement.replace(c_ast.EmptyStatement())
        
        # Translate ckt members to $simparam
        self._translate_ckt_simparam(load_func, in_ckt_var, "lconst")

        # Remove assignments to non-existent fields
        transform.nonexistent_field_reduction(load_func, self.cname["inst"], self.cname["mod"], instance_var, model_var)

        # Translate states from state vector
        self._translate_states(load_func, in_ckt_var, instance_var)

        # Process ignored local variables
        self._ignore_locals("load", load_func)

        # Remove unused locals
        self._unused_locals("load", load_func)

        # print(compiler.dump_c(load_func))
        # 1/0
       
        # Process ignored states (in same way as ignored local varables)
        # Assignments to states take place only in the load function 
        self._ignore_states(load_func, in_ckt_var, instance_var)

        # Collect Jacobian contributions and terms (linear and nonlinear)
        # List of all terms (identifiers) that occur on the RHS of += and -= matrix expressions
        # ASSUMPTION: we assume all RHS expressions are sums of identifiers or constants
        jac_terms = set()

        # Dictionary of Jacobian contributions
        # Key is a pair of instance struct fields that hold node indices
        # Value is a a C AST of a sum of terms where each term 
        # is an expression prefixed by a unary + or - 
        jac_contrib = {}

        # Constant Jacobian contributions outside flow node equations
        # Key is a pair of instance struct fields that hold node indices
        # Value is the constant value 
        jac_constant={}

        # Make a set of VA names from exclude_jacobian_terms
        if "exclude_jacobian_terms" in self.cfg:
            jac_exclude = { self._resolve_to_va(*k) for k in self.cfg["exclude_jacobian_terms"] } 
        else:
            jac_exclude = {}

        # Make a set of VA names from exclude_assignments
        if "exclude_assignments" in self.cfg:
            ass_exclude = { self._resolve_to_va(*k) for k in self.cfg["exclude_assignments"] } 
        else:
            ass_exclude = {}

        # Make a set of VA name from linear_jacobian_terms
        if "linear_jacobian_terms" in self.cfg:
            jac_force_lin = { self._resolve_to_va(*k) for k in self.cfg["linear_jacobian_terms"] } 
        else:
            jac_force_lin = {}

        # Make a set of VA name from nonlinear_jacobian_terms
        if "nonlinear_jacobian_terms" in self.cfg:
            jac_force_nonlin = { self._resolve_to_va(*k) for k in self.cfg["nonlinear_jacobian_terms"] } 
        else:
            jac_force_nonlin = {}

        # Make a set of VA name from forced_removal_nonlinear_terms
        if "forced_removal_nonlinear_terms" in self.cfg:
            forced_removal_nonlinear_terms = { self._resolve_to_va(*k) for k in self.cfg["forced_removal_nonlinear_terms"] } 
        else:
            forced_removal_nonlinear_terms = {}

        # Counters
        jacobian_term_seen = {}
        jacobian_term_removed = {}

        # Look for these two patterns where instance_var is an instance field 
        # corresponding to a matrix entry pointer. We collected those in 
        # the self.data["matrix_map"] dictionary. 
        pat1 = compiler.ccex("*("+instance_var+"->"+"_) += _")
        pat2 = compiler.ccex("*("+instance_var+"->"+"_) -= _")
        for node, placement, _ in Hierarchy(load_func).matches(
            lambda node: (
                astlib.compare_nodes(node, pat1, wildcard="_") or
                astlib.compare_nodes(node, pat2, wildcard="_")
            ) and 
            node.lvalue.expr.field.name in self.data["matrix_map"]
        ): 
            # node is the += or -= AST node that updates the matrix entry
            # Jacobian contribution coordinates (a pair of RHS index fields names)
            pos = self.data["matrix_map"][node.lvalue.expr.field.name]

            # Get rvalue
            rvalue = node.rvalue
            
            # Get row node
            posRow, posCol = pos

            # Evaluate rvalue (works only for constants)
            val = evaluate.eval_expr(rvalue)
            # Add sign
            if node.op == "-=" and val is not None:
                val = -val

            # Constant contribution
            if val is not None and val!=0:
                if posCol in self.data["flow_node_fields"]:
                    # Flow node column, look for +/-1 to identify the branch endpoints
                    # Eliminate +/-1 entries correspondign to branch endpoints

                    # Is it 1 or -1
                    if val==1:
                        # Positive branch node
                        if self.data["flow_node_fields"][posCol][1] is not None:
                            print(compiler.dump_c(node))
                            raise Exception("Positive node of a branch is ambiguous")
                        self.data["flow_node_fields"][posCol][1] = posRow
                        if self.debug>0:
                            print("  Found + node of branch", posCol, ":", posRow)
                    elif val==-1:
                        # Negative branch node
                        if self.data["flow_node_fields"][posCol][2] is not None:
                            print(compiler.dump_c(node))
                            raise Exception("Negative node of a branch is ambiguous")
                        self.data["flow_node_fields"][posCol][2] = posRow
                        if self.debug>0:
                            print("  Found - node of branch", posCol, ":", posRow)
                    else:
                        # Remember contribution
                        jac_constant[pos] = val
                        if self.debug>0:
                            print("  Constant Jacobian contribution", pos, ":", val)
                else:
                    # Any other equation, remember constant contribution
                    jac_constant[pos] = val
                    if self.debug>0:
                        print("  Constant Jacobian contribution", pos, ":", val)
            else:
                # A term is OK if it contains only constants, jac_exclude IDs, 
                # unary ops, and binary ops
                def term_ok(placement, jac_exclude):
                    for node, _, _ in Hierarchy(placement).matches(
                        lambda node: not (
                            isinstance(node, c_ast.Constant) or
                            ( isinstance(node, c_ast.ID) and node.name in jac_exclude ) or
                            isinstance(node, c_ast.UnaryOp) or
                            isinstance(node, c_ast.BinaryOp)
                        )
                    ):
                        return False
                    return True
                
                # Not a constant contribution
                # Check all multiplications and divisions, if mutiplying or dividing 
                # with anything else but exclude_jacobian_terms, panic. 
                for term, term_p, _ in Hierarchy(Placement(node, "rvalue")).matches(
                    lambda node: isinstance(node, c_ast.BinaryOp) and
                    node.op in [ "*", "/" ]
                ):
                    if term.op=="/":
                        # Division, check second operand
                        # Must be a constant or in exclude_jacobian_terms
                        if not term_ok(Placement(term, "right"), jac_exclude):
                            print(compiler.dump_c(term))
                            raise Exception("Jacobian term: second argument of division cannot be handled.")
                    else:
                        # Multiplication, check both arguments
                        if not (
                            term_ok(Placement(term, "left"), jac_exclude) or 
                            term_ok(Placement(term, "right"), jac_exclude)
                        ):
                            print(compiler.dump_c(term))
                            raise Exception("Jacobian term: multiplication argument cannot be handled.")

                # Collect all identifiers on RHS (linear and nonlinear). 
                # All variables have been translated. There should be no more -> stuff. 
                # If we find one, panic. 
                for term, _, _ in Hierarchy(Placement(node, "rvalue")).matches(
                    lambda node: isinstance(node, c_ast.ID) or
                    isinstance(node, c_ast.StructRef)
                ):
                    # Term is an identifier or an a->b term on the RHS of node  
                    # Panic on a->b stuff
                    if isinstance(node, c_ast.StructRef):
                        print(compiler.dump_c(node))
                        raise Exception(str(node.coord)+" : cannot handle struct references.")

                    # Do not add terms listed in exclude_jacobian_terms
                    if term.name in jac_exclude:
                        continue

                    # Assume identifiers and +/- operators
                    jac_terms.add(term.name)

                # Build Jacobian footprint (linear and nonlinear part)
                # cont is an rvalue expression prefixed with unary + or -
                if node.op == "+=":
                    cont = c_ast.UnaryOp("+", node.rvalue)
                else:
                    cont = c_ast.UnaryOp("-", node.rvalue)

                # Store under key pos, which is the struct field holding the matrix entry pointer 
                if pos in jac_contrib:
                    # Append to existing expression in jac_contrib
                    jac_contrib[pos] = c_ast.BinaryOp("+", jac_contrib[pos], cont)
                else:
                    # Create new expression in jac_contrib
                    jac_contrib[pos] = cont

            # Remove Jacobian contribution statement
            placement.replace(c_ast.EmptyStatement())

        if self.debug>0:
            print("  Jacobian contributions")
            for pos, e in jac_contrib.items():
                print("    ", pos, compiler.dump_c(e))
            print("  Jacobian terms:")
            for t in jac_terms:
                print("    ", t)
            
        # Check flow nodes
        if self.debug>0:
            print("  Flow nodes:")
        for fn, [br, pn, nn] in self.data["flow_node_fields"].items(): 
            if self.debug>0:
                print("    ", fn, ": VA name", br, ":", pn, nn)
            if pn is None:
                raise Exception("Positive branch node corresponding to flow node "+fn+" is not defined.")

        # Process RHS contributions

        # Residual contributions dictionary. 
        # Key is the field name of a node index. 
        # Value is the AST of the residual contribution. 
        # It is a sum of expressions prefixed with unary + or -. 
        residual = {}

        # Jacobian terms (ID names) that correspond to nonlinear residual contributions. 
        jac_terms_nl = set()

        # List of Jacobian terms (ID names) that might correspond to linear residual contributions. 
        scan_vars = set()

        # Look for these two patterns where in_ckt_var is the variable holding 
        # the circuit structure from which we obtain the old solution vector. 
        # instance_var is the variable holding the instance structure from which 
        # we obtain node indices (indices into the solution vector). 
        # We make sure that in ->_ the _ is an instance field of a node index. 
        pat1 = compiler.ccex("*("+in_ckt_var+"->CKTrhs + "+instance_var+"->_) += _")
        pat2 = compiler.ccex("*("+in_ckt_var+"->CKTrhs + "+instance_var+"->_) -= _")
        for node, placement, _ in Hierarchy(load_func).matches(
            lambda node: (
                astlib.compare_nodes(node, pat1, wildcard="_") or
                astlib.compare_nodes(node, pat2, wildcard="_")
            ) and (
                # Internal node
                node.lvalue.expr.right.field.name in self.data["node_field_to_va"] or
                # Flow node
                node.lvalue.expr.right.field.name in self.data["flow_node_fields"]
            )
        ):  
            # node is the += or -= AST node that updates the RHS entry

            # Get node index field name
            node_field = node.lvalue.expr.right.field.name

            # Read contribution, change the RHS sign because we want residual, not RHS
            if node.op == "+=":
                contrib = c_ast.UnaryOp("-", node.rvalue)
            else:
                contrib = c_ast.UnaryOp("+", node.rvalue)

            # contrib is now the residual contribution with linearized nonlinear residuals 
            # subtracted from nonlinear terms, but without linear residual terms 
            # (SPICE equation formulation). 

            # print("Before: ", node_field, "<+", dump_c(node.rvalue))

            # Residual contributions contain terms of the form -J*v(node) where J 
            # is a Jacobian contribution. Any Jacobian term that appears in the 
            # residual is a linearized residual subtracted from nonlinear terms. 
            # Now we know J is the Jacobian contribution of a nonlinear term. 
            # Change J to 0 in residual contribution to eliminate it. 
            # Add them to the list of nonlinear Jacobian terms. 
            # If J is not a Jacobian contribution of a nonlinear term, add it to 
            # the list of scan_vars. These Jacobian contributions may have been 
            # subtracted earlier during model evaluation. Later we will scan the whole 
            # evaluation function to determine which scan_vars correspond to linear 
            # Jacobian contributions (i.e. do not appear in the residual expressions). 
            for t, tp, _ in Hierarchy(Placement(contrib, "expr")).matches(
                lambda node: isinstance(node, c_ast.ID)
            ):
                # Look for identifiers in contrib, see if they are Jacobian terms
                if t.name in jac_terms:
                    # Increase term seen counter
                    jacobian_term_seen[t.name] = jacobian_term_seen.get(t.name, 0) + 1
                    # Is it not a forced linear term
                    if t.name not in jac_force_lin:
                        # Add to nonlinear Jacobian terms and remove it
                        jac_terms_nl.add(t.name)
                        tp.replace(c_ast.Constant("int", "0"))
                        # Increase term removed counter
                        jacobian_term_removed[t.name] = jacobian_term_removed.get(t.name, 0) + 1
                else:
                    # Not a Jacobian term, add to scan vars
                    scan_vars.add(t.name)

            # print("After: ", node_field, "<+", dump_c(node.rvalue))
            
            # Eliminate terms that are zero
            evaluate.simplify_zero(contrib)

            # print("Negative residual of", node_field, "=", dump_c(contrib))

            # Get Verilog-A name of the node to which this contribution goes
            if node_field in self.data["node_field_to_va"]:
                # Get VA name of internal node
                rnode = self.data["node_field_to_va"][node_field]
            else:
                # Get branch name of flow node
                rnode, _, _ = self.data["flow_node_fields"][node_field]

            # Store
            if rnode in residual:
                # Add to existing contribution
                residual[rnode] = c_ast.BinaryOp("+", residual[rnode], contrib)
            else:
                # Create a new contribution
                residual[rnode] = contrib

            # Remove assignment for AST
            placement.replace(c_ast.EmptyStatement())

        # scan_vars holds the names of variables that need to be explored further

        if self.debug>0:
            print("  Nonlinear residual contributions processed")
            print("    Nonlinear residual contributions with Jacobian terms removed:")
            for rnode, expr in residual.items():
                print("      ", rnode, ":", compiler.dump_c(expr))
            
            print("    Nonlinear Jacobian terms after residual procesing:")
            for t in jac_terms_nl:
                print("      ", t)
            print("    Variables that need to be explored further:")
            for t in scan_vars:
                print("      ", t)

        # Scan evaluation function repeatedly. 
        # Look for assignments to scan_vars that have not been processed yet. 
        if self.debug>0:
            print("  Looking for linear Jacobian terms in the evaluation function")

        processed_scan_vars = set()
        while len(scan_vars)>0:
            new_scan_vars = set()
            
            # Look for assignments to identifiers. 
            # If an identifier is a scan_vars members, 
            # but not in processed_scan_vars, 
            # and not in ass_exclude, 
            # remove all nonlinear jacobian terms from assignment. 
            for node, placement, _ in Hierarchy(load_func).matches(
                lambda node: isinstance(node, c_ast.Assignment) and 
                isinstance(node.lvalue, c_ast.ID) and
                node.lvalue.name in scan_vars and 
                node.lvalue.name not in processed_scan_vars and 
                node.lvalue.name not in ass_exclude
            ):
                # Assignment before change
                txt_pre = compiler.dump_c(node)
                
                # Look for Jacobian terms on the rhs of the assignment. 
                # All Jacobian terms found correspond to nonlinear 
                # residual contributions. 
                # Replace them with 0 and mark them as nonlinear, 
                # i.e. add them to jac_terms_nl. 
                # Other identifiers that are Jacobian terms need further 
                # processing as they may correspond to linear or nonlinear 
                # residual contributions. Add them to new_scan_vars. 
                replaced = False
                for t, tp, _ in Hierarchy(Placement(node, "rvalue")).matches(
                    lambda node: isinstance(node, c_ast.ID)
                ):
                    # Jacobian terms found in residuals are assumed to be nonlinear
                    # with the exception of terms listed in linear_jacobian_terms
                    if t.name in jac_terms or t.name in forced_removal_nonlinear_terms:
                        # Increase term seen counter
                        jacobian_term_seen[t.name] = jacobian_term_seen.get(t.name, 0) + 1
                        # Is it not a forced linear term
                        if t.name not in jac_force_lin:
                            if t.name in jac_terms:
                                jac_terms_nl.add(t.name)
                            tp.replace(c_ast.Constant("int", "0"))
                            replaced = True
                            # Increase term removed counter
                            jacobian_term_removed[t.name] = jacobian_term_removed.get(t.name, 0) + 1
                        # else:
                        #     # Add forced linear terms to scan vars
                        #     new_scan_vars.add(t.name)
                    else:
                        # Add terms that are not Jacobian terms to scan vars
                        new_scan_vars.add(t.name)
                
                # Simplify expression to remove zero terms
                if replaced:
                    evaluate.simplify_zero(node)

                if self.debug>0 and replaced:
                    print("    Assignment:", txt_pre)
                    print("     Processed:", compiler.dump_c(node))

            # Add scan_vars to processed_scan_vars
            processed_scan_vars.update(scan_vars)
            
            # In next pass process new_scan_vars
            scan_vars = new_scan_vars
        
        # All terms listed in jac_force_nonlin are added to nonlinear terms list
        # This means that even if a Jacobian term is never encountered in residuals
        # it is still treated as a nonlinear term. 
        jac_terms_nl = jac_terms_nl.union(jac_force_nonlin)

        if self.debug>0:
            print("  Final list of nonlinear Jacobian terms (name, encountered, removed):")
            for t in jac_terms_nl:
                print("    ", t, jacobian_term_seen.get(t, 0), jacobian_term_removed.get(t, 0))
        
        # Make a list of linear Jacobian contributions, sort it
        jac_terms_lin = sorted(list(jac_terms.difference(jac_terms_nl)))
        if self.debug>0:
            print("  Final list of linear Jacobian terms (name, encountered, removed):")
            for t in jac_terms_lin: 
                print("    ", t, jacobian_term_seen.get(t, 0), jacobian_term_removed.get(t, 0))

        # We need linear Jacobian contributions to reconstruct 
        # linear residual contributions. Therefore we set nonlinear 
        # Jacobian terms to zero in all Jacobian contributions 
        # and simplify expressions. 
        to_remove = []
        for key, c in jac_contrib.items():
            for node, placement, _ in Hierarchy(c).matches(
                lambda node: isinstance(node, c_ast.ID)
            ):
                if node.name in jac_terms_nl:
                    placement.replace(c_ast.Constant("int", "0"))
            
            # Fix +/- with 0
            evaluate.simplify_zero(c)

            # Evaluate contribution, if result is zero, add its key 
            # to the remove list. 
            e = evaluate.eval_expr(c)
            if e is not None and e==0:
                to_remove.append(key)

        # Remove all Jacobian contributions marked for removal. 
        for key in to_remove:
            del jac_contrib[key]

        if self.debug>0:
            print("  Linear Jacobian contributions:")
            for pos, e in jac_contrib.items():
                print("    ", pos, ":", compiler.dump_c(e))
        
        # Compute factor for each linear Jacobian term
        if self.debug>0:
            print("  Linear Jacobian term weights for Jacobian contributions:")
        
        # Handle flow node equation
        # Eliminate +-1 in flow branch row and collect the pairs (+node, -node)
        # Panic on implicit equation
        pairs = {}
        to_delete = []
        for pos, val in jac_constant.items():
            posRow, posCol = pos
            # Make empty pair if needed
            if posRow not in pairs:
                pairs[posRow] = [None, None]
            # Collect positive and negative node
            if posRow in self.data["flow_node_fields"] and (val==1 or val==-1):
                # Flow node equation, 1 or -1 constant value
                # Check if these are + and - nodes of the branch
                _, np, nn = self.data["flow_node_fields"][posRow]
                # If not, move on to next constant entry
                if posCol not in [np, nn]:
                    continue
                # Mark for deletion
                to_delete.append(pos)
                # Check and store
                if val==1:
                    if pairs[posRow][0] is not None:
                        raise Exception("Multiple entries for positive node in branch equation "+posRow)
                    pairs[posRow][0] = posCol
                else:
                    if pairs[posRow][1] is not None:
                        raise Exception("Multiple entries for negative node in branch equation "+posRow)
                    pairs[posRow][1] = posCol
        
        # Delete constant contributions +/-1 collected from branch equations
        for pos in to_delete:
            del jac_constant[pos]
        
        # Check collected pairs and mark flow equations for which the residual needs to be negated
        negated_flow_residuals = set()
        for row, [pair_p, pair_n] in pairs.items():
            # Incomplete pair means that one of the two nodes is ground
            # This is not an error!
            # if pair_p is None or pair_n is None:
            #     raise Exception("Incomplete pair of nodes found, branch equation "+posRow+" is possibly implicit.")
            if pair_p==pair_n:
                raise Exception("Same-sign pair of nodes found, branch equation "+posRow+" is possibly implicit.")
            # Get branch information
            _, np, nn = self.data["flow_node_fields"][row]
            # Check
            if np==pair_p and nn==pair_n:
                # Equation of the form vnp - vnn - V(x) = 0
                # Residual is V(x), so what we collected as RHS contribution 
                # and negated yielding -V(x) needs to be negated again. 
                # Negation is performed when residual contributions are dumped. 
                if self.debug>0:
                    print("  Residual sign for row "+row+" must be negated.")
            
                negated_flow_residuals.add(row)
        
        # xlat0 is a dictionary with pairs (None, linear Jac term) for key
        # holding the corresponding Jacobian term value. It is used for 
        # extracting Jacobian term factors by setting a particular Jacobian 
        # term value to 1 and then evaluating the whole Jacobian contribution. 
        # Initially we set the factors to 0. 
        xlat0 = { (None, t): 0 for t in jac_terms_lin }
        
        # facs is a dictionary with a node pair for key. 
        # Instance struct field names holding node indices are used. 
        # Values are lists of Jacobian term factors in the same 
        # order as Jacobian terms are listed in jac_terms_lin. 
        facs = {}
        for (rnode, cnode), contrib in jac_contrib.items():
            # Initial factor list is empty
            fac = []
            # Go through all linear Jacobian terms
            for lt in jac_terms_lin:
                # Make a copy of xlat0
                xlat = copy.deepcopy(xlat0)
                # and set the lt Jacobian term to 1
                # all other terms are 0. 
                xlat[(None, lt)] = 1
                # Evaluation of the contribution returns the factor at Jacobian term lt
                val = evaluate.eval_expr(contrib, xlat)
                # If None, we cannot evaluate
                if val is None:
                    # Try to simplify
                    cval = copy.deepcopy(contrib)
                    # Substitute
                    transform.SubstituteValues(xlat)(cval)
                    # Simplify 1, 0, +/-
                    evaluate.simplify_zero(cval)
                    evaluate.simplify_one(cval)
                    cval = evaluate.remove_pm_seq(cval)
                    # Check if contains only constants, excluded Jacobian terms and unary/binary ops
                    if not ConstantChecker(jac_exclude)(cval):
                        print(contrib)
                        raise Exception("Expression "+compiler.dump_c(cval)+" is not constant.")
                    val = cval
                # If evaluation fails to produce a number, panic
                if val is None:
                    print(contrib)
                    raise Exception("Cannot evaluate "+compiler.dump_c(contrib)+" for "+str(xlat))
                # Append computed factor to factors list
                fac.append(val)
            # Store in facs dictionary
            facs[rnode, cnode] = fac
            # Print Jacobian term factors for a particular Jacobian contribution
            if self.debug>0:
                print("    ", (rnode, cnode), ":", fac)
        
        # Start a compound statement block where residual contributions are listed
        # Add a comment before residual contributions are emited in Verilog-A
        resblk = [
            compiler.ccex('VA_LITERAL_OUTPUT("")'), 
            compiler.ccex('VA_LITERAL_OUTPUT("// Residuals")')
        ]
        
        # List of all voltage nodes
        vnodes = list(self.data["node_field_to_va"].keys())
        # List of all flow nodes
        fnodes = list(self.data["flow_node_fields"].keys())
        # Go through all nodes and handle their residual components
        for resnode in vnodes+fnodes:
            expr = None
            # Go through all linear Jacobian terms
            for tndx, term in enumerate(jac_terms_lin):
                # Compute a dictionary with node field for key and 
                # Jacobian term factor for value
                w4n = {}
                for node in vnodes:
                    # Get Jacobian contribution from all nodes (columns)
                    # resnode is the row (residual) field name, node is the input node (field) name
                    if (resnode, node) not in jac_contrib:
                        # No Jacobian contrib to row resnode in column node
                        continue
                    # Get Jacobian term factor from facs
                    fac = facs[resnode, node][tndx]
                    if node not in w4n:
                        # node is not in w4n, create new entry 
                        w4n[node] = fac
                    else:
                        # node is already there, add factor
                        w4n[node] += fac
                
                # Collect linear residual voltage node pairs into terms of the form
                # factor*V(a,b) and factor*V(a). 
                collected_pairs = self._collect_node_pairs(w4n)
                if self.debug>0 and len(collected_pairs)>0:
                    print("  Collected linear node pairs for residual of", resnode, ": term", term)
                    for pair, w in collected_pairs.items():
                        print("    ", pair, ":", w)
                if self.debug>0 and len(w4n)>0:
                    print("  Unpaired contributions for residual of", resnode, ": term", term)
                    for node, upe in w4n.items():
                        print("    ", node, ":", compiler.dump_c(upe))

                # Sort the pairs according to w 
                tmplst = sorted([(pair, w) for pair, w in collected_pairs.items()], key=lambda x: x[1])
                
                # Build linear residual contributions from voltages of voltage nodes
                # for (n1, n2), w in collected_pairs.items():
                for (n1, n2), w in tmplst:
                    vterm = self._column_accessor(n1, n2, fact=w)
                    vterm = c_ast.BinaryOp("*", c_ast.ID(term), vterm)
                    expr = self._extend_expr(expr, vterm)

                # Build unpaired linear residual contributions from voltages of voltage nodes
                # for n, w in w4n.items()
                for n, w in w4n.items():
                    vterm = self._column_accessor(n1, None, fact=w)
                    vterm = c_ast.BinaryOp("*", c_ast.ID(term), vterm)
                    expr = self._extend_expr(expr, vterm)
                    
                # Now handle linear terms in columns corresponding to branch currents
                for node, (vabr, _, _) in self.data["flow_node_fields"].items():
                    if (resnode, node) not in jac_contrib:
                        continue

                    # Add linear branch flow term
                    vterm = self._column_accessor(node, fact=term)
                    expr = self._extend_expr(expr, vterm)

            # Add nonlinear part
            if resnode in self.data["node_field_to_va"]:
                # Voltage node residual
                resvanode = self.data["node_field_to_va"][resnode]
                if resvanode in residual:
                    expr = self._extend_expr(expr, residual[resvanode])
            else:
                # Flow node residual
                br, _, _ = self.data["flow_node_fields"][resnode]
                if br in residual:
                    # Change sign of residual if needed
                    if resnode in negated_flow_residuals:
                        resflow = c_ast.UnaryOp("-", residual[br])
                    expr = self._extend_expr(expr, resflow)
            
            # Add constant part
            for (crow, ccol), c in jac_constant.items():
                if crow==resnode:
                    vterm = self._column_accessor(ccol, fact=c)
                    expr = self._extend_expr(expr, vterm)

            # If expr is None, nothing was collected
            if expr is None:
                continue

            # Remove sequences of unary +/- operators from expression
            expr = evaluate.remove_pm_seq(expr)

            # Add residual contribution to compound statement block
            if expr is not None:
                resblk.append(
                    c_ast.Assignment("<+", 
                        self._row_accessor(resnode), 
                        expr
                    )
                )

        if self.debug>0:
            print("  Residual contributions:")
            print(compiler.dump_c(c_ast.Compound(resblk), 4))
        
        # Find input statements, translate them to Verilog-A
        self._translate_inputs(load_func, in_ckt_var, instance_var)
        
        # Translate output
        self._process_messages(load_func)

        # Compact so that goto handling will stand a better chance
        transform.compact(load_func)

        # print(compiler.dump_c(load_func))
        # 1/0
        
        # Check if labels are reachable
        self._check_label_reachability(load_func)

        # Transform gotos
        self._transform_gotos(load_func, "load")

        if self.has_goto(load_func):
            print(compiler.dump_c(load_func))
            raise Exception("Unhandled goto found in load function.")

        # Cleanup
        self._remove_labels(load_func)
        self._cleanup_statements(load_func)

        # Add residual contributions block at the end
        if not self.cfg.get("skip_residuals", False):
            load_func.body.block_items.extend(resblk)
        
        if self.cfg.get("output_preprocessed_code", False):
            print(compiler.dump_c(load_func))
        