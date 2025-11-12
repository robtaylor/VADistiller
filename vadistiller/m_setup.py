# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pprint import pprint
from pycparser import c_generator, c_ast

from .astlib import *
from .compiler import *
from . import transform, compiler, evaluate

class SetupMixin:
    def process_setup(self, tag="setup"):
        """
        *tag* .. tag given to device setup file at load.  
        """
        if self.debug>0:
            print("Processing device setup")

        # Setup function
        ast = self.data["ast"][tag]
        setup_func = func_def(ast, self.cfg["setup_func"])
        if setup_func is None:
            raise Exception("Setup function not found")

        in_model_var = setup_func.decl.type.args.params[1].name
        in_ckt_var = setup_func.decl.type.args.params[2].name
        in_states_var = setup_func.decl.type.args.params[3].name

        # Initial if folding
        transform.fold_ifs(setup_func, self.cfg["initial_if_folding"], None)

        # Eliminate model and instance loops
        model_var = transform.eliminate_model_loop(setup_func, in_model_var)
        instance_var = transform.eliminate_instance_loop(setup_func, model_var)
        if self.debug>0:
            print("  Circuit pointer is", in_ckt_var)
            print("  Model pointer is", model_var)
            print("  Instance pointer is", instance_var)

        # Eliminate multiplier
        self._mfactor_reduction(instance_var, setup_func)

        # Assume ignored parameters are not given, remove assignments to them
        transform.ignored_parameter_reduction(setup_func, self.data["iptab"], self.data["mptab"], instance_var, model_var)

        # Translate cp_getvar
        self._translate_getvar(setup_func, "const")

        # Process local declarations
        self._process_local_declarations(setup_func, "setup")

        # Translate ckt members to $simparam
        self._translate_ckt_simparam(setup_func, in_ckt_var, "const")
        
        # Eliminate sensitivity stuff
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.If) and 
            Hierarchy(node).exists(
                lambda node: isinstance(node, c_ast.StructRef) and
                    node.name.name == in_ckt_var and 
                    node.field.name == "CKTsenInfo"
            )
        ):
            placement.replace(c_ast.EmptyStatement())
        
        # Look for SMPmakeElt
        matrix_map = {}
        dowhile_placement = None
        while True:
            nfunc, pfunc, smphist = Hierarchy(setup_func).first(
                lambda node: isinstance(node, c_ast.FuncCall) and
                isinstance(node.name, c_ast.ID) and 
                node.name.name == "SMPmakeElt"
            )
            if nfunc is not None:
                # Extract nodes and matrix entry
                n1 = nfunc.args.exprs[1].field.name
                n2 = nfunc.args.exprs[2].field.name
                mptr = pfunc.parent.lvalue.field.name
                matrix_map[mptr] = (n1, n2)
                if self.debug>0:
                    print("  Found matrix entry", mptr, ":", n1, n2)
                
                # Look for wrapping do { ... } while (0);
                for ph in reversed(smphist):
                    nh = ph.node()
                    if isinstance(nh, c_ast.DoWhile):
                        cv = evaluate.eval_expr(nh.cond)
                        if cv is not None and not cv:
                            # Found wrapping do while
                            dowhile_placement = ph
                
                if dowhile_placement is not None:
                    # Remove do while
                    dowhile_placement.replace(c_ast.EmptyStatement())
                else:
                    # do while not found, remove assignment
                    phist[-2].replace(c_ast.EmptyStatement())
            else:
                # No more SMPmakeElt
                break
        
        # Graft matrix entries
        if "graft_matrix_entries" in self.cfg:
            for e, (n1, n2) in self.cfg["graft_matrix_entries"].items():
                print("  Grafting matrix entry", e, ":", n1, n2)
            matrix_map.update(self.cfg["graft_matrix_entries"])
        
        self.data["matrix_map"] = matrix_map

        # Remove all assignments to allocated matrix entry pointers
        # We do not need them because all information on who is collapsed with who 
        # is in the node collapses. 
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
                isinstance(node.lvalue, c_ast.StructRef) and 
                isinstance(node.lvalue.name, c_ast.ID) and 
                node.lvalue.name.name == instance_var and 
                isinstance(node.lvalue.field, c_ast.ID) and 
                node.lvalue.field.name in matrix_map
        ):
            placement.replace(c_ast.EmptyStatement())

        # Eliminate SPICE OPUS floating nodes check 
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.If) and 
                Hierarchy(node.cond).exists(
                    lambda node: isinstance(node, c_ast.StructRef) and
                    node.name.name == in_ckt_var and 
                    node.field.name == "CKTnoFloatNodesCheck"
                )
        ):
            placement.replace(c_ast.EmptyStatement())
        
        # Remove instanceVar->stateMember = statesVar
        # This code stores the states vector start entry index
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
                # isinstance(node.lvalue, c_ast.StructRef) and
                # node.lvalue.name.name == instance_var and
                # node.lvalue.field.name == self.data["state_field_name"] and
                isinstance(node.rvalue, c_ast.UnaryOp) and
                node.rvalue.op == "*" and
                isinstance(node.rvalue.expr, c_ast.ID) and
                node.rvalue.expr.name == in_states_var
        ):
            placement.replace(c_ast.EmptyStatement())
        
        # Remove *statesVar += ...
        # This code allocates a piece of states vector by increasing 
        # the value pointed to by statesVar. 
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
                node.op == "+=" and 
                isinstance(node.lvalue, c_ast.UnaryOp) and
                node.lvalue.op == "*" and
                isinstance(node.lvalue.expr, c_ast.ID) and
                node.lvalue.expr.name == in_states_var
        ):
            placement.replace(c_ast.EmptyStatement())
        
        # Find all calls to CKTmkCur
        # Collect all internal flow nodes
        local_flow_node_fields = []
        for (ass, ass_p, ass_h) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
                isinstance(node.rvalue, c_ast.FuncCall) and 
                node.rvalue.name.name=="CKTmkCur"
        ):
            # Get CKTmkCur() call
            call = ass.rvalue

            # Extract error, tmp, and node name (*name)
            error_name = ass.lvalue.name
            tmp_name = call.args.exprs[1].expr.name
            node_name = evaluate.eval_expr(call.args.exprs[3])

            # Find enclosing compound statement in call's history
            blk, blk_p, _ = ReverseSearcher(
                lambda node: isinstance(node, c_ast.Compound)
            )(ass_h)

            # Remove CKTmkCur() call
            ass_p.replace(c_ast.EmptyStatement())

            # Remove if (error) ... block
            for (node, placement, _) in Hierarchy(blk).matches(
                lambda node: isinstance(node, c_ast.If) and
                isinstance(node.cond, c_ast.ID) and 
                node.cond.name == error_name
            ):
                placement.replace(c_ast.EmptyStatement())

            # Find node assignment 
            #   instanceVar->nodeMember = tmp->number
            # Extract node field name, remove assignment. 
            (node, placement, _) = Hierarchy(blk).first(
                lambda node: isinstance(node, c_ast.Assignment) and
                isinstance(node.lvalue, c_ast.StructRef) and 
                node.lvalue.name.name == instance_var and
                isinstance(node.rvalue, c_ast.StructRef) and
                node.rvalue.name.name == tmp_name and
                node.rvalue.field.name == "number"
            )
            fldname = node.lvalue.field.name
            placement.replace(c_ast.EmptyStatement())
            # Add node field to local_flow_node_fields
            local_flow_node_fields.append(fldname)

            vaname = self.cfg["flows_xlat"].get(node_name, node_name)

            if self.debug>0:
                print("  Adding flow node", node_name, ":", fldname, ": VA branch", vaname)
        
            # Store in distiller
            self.data["flow_node_fields"] = { fn: [vaname, None, None] for fn in local_flow_node_fields }

            # Remove instance structure field
            self._va_remove(self.cname["inst"][fldname]["vaname"])

            # Remove error variable
            self._va_remove(error_name)
        
        # Find all calls to CKTmkVolt
        # This code creates internal nodes when needed. 
        # Verilog-A always creates internal nodes and then collapses them 
        # if they are not needed. We set up node collapsing code here. 
        local_node_fields = []
        for (ass, ass_p, ass_h) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
                isinstance(node.rvalue, c_ast.FuncCall) and 
                node.rvalue.name.name=="CKTmkVolt"
        ):
            # Get CKTmkVolt() call
            call = ass.rvalue
            
            # Extract error, tmp, and node name (*name)
            error_name = ass.lvalue.name
            tmp_name = call.args.exprs[1].expr.name
            node_name = evaluate.eval_expr(call.args.exprs[3])
            
            # Find enclosing compound statement in call's history
            blk, blk_p, _ = ReverseSearcher(
                lambda node: isinstance(node, c_ast.Compound)
            )(ass_h)
            
            # Remove CKTmkVolt() call
            ass_p.replace(c_ast.EmptyStatement())

            # Remove if (error) ... block
            for (node, placement, _) in Hierarchy(blk).matches(
                lambda node: isinstance(node, c_ast.If) and
                isinstance(node.cond, c_ast.ID) and 
                node.cond.name == error_name
            ):
                placement.replace(c_ast.EmptyStatement())
            
            # Find node assignment 
            #   instanceVar->nodeMember = tmp->number
            # Extract node field name, remove assignment. 
            (node, placement, _) = Hierarchy(blk).first(
                lambda node: isinstance(node, c_ast.Assignment) and
                isinstance(node.lvalue, c_ast.StructRef) and 
                node.lvalue.name.name == instance_var and
                isinstance(node.rvalue, c_ast.StructRef) and
                node.rvalue.name.name == tmp_name and
                node.rvalue.field.name == "number"
            )
            fldname = node.lvalue.field.name
            # Add node field to local_node_fields
            local_node_fields.append(fldname)

            # Translate SPICE3 internal node name into a Verilog-A node name if a translation exists. 
            # Otherwise the node name equals Verilog-A node name. 
            # Add to node_field_to_va dictionary that translates node field name 
            # into Verilog-A node name. 

            # Check if the node_name is in internals_xlat
            # Check if this node is already listed in node_filed_to_va
            if fldname in self.data["node_field_to_va"]:
                # Yes, get its vaname
                vaname = self.data["node_field_to_va"]
            else:
                # No, assign a VA name to it via internals_xlat
                if node_name in self.cfg["internals_xlat"]:
                    # Translation is available
                    vaname = self.cfg["internals_xlat"][node_name]
                else:
                    # No translation, keep untranslated
                    vaname = node_name
                self.data["node_field_to_va"][fldname] = vaname
            
            # Nodes for unconnected terminals are marked with -1 in SPICE3. 
            # This convention is used by Berkeley SOI models and VDMOS. 
            # In Verilog-A there is no need to create internal nodes
            # that are not connected. 
            # In VDMOS the two thermal nodes and the internal flow node 
            # should collapse to ground if the thermal model is off. 
            # In that case you should not connect them because they will 
            # act as ground. 

            # Remove instance structure field, but only if it exists
            # If this is the creation of an unconnected terminal then its 
            # instance structure field was removed when terminals were collected. 
            if fldname not in self.data["terminal_fields"]:
                self._va_remove(self.cname["inst"][fldname]["vaname"])
            
            if self.debug>0:
                print("  Adding internal node", node_name, ":", fldname, ": VA node", vaname)

            # Remove node assignment
            placement.replace(c_ast.EmptyStatement())

            # Local variables are all translated by now. 
            # Their names equal Verilog-A namespace names. 
            # Remove error variable from C namespace and from Verilog-A namespace. 
            if error_name in self.vanames:
                cname, name = self.vanames[error_name]
                self._va_remove(error_name)
                self._c_remove(cname, name)

        # Graft internal nodes that are not created via CKTmkVolt()
        if "graft_internals" in self.cfg:
            for vaname, fldname in self.cfg["graft_internals"]:
                if self.debug>0:
                    print("  Grafting internal node", vaname, ":", fldname)
                # Add to node field to Verilog-A node name translator
                self.data["node_field_to_va"][fldname] = vaname
                # Add to local node field names
                local_node_fields.append(fldname)
        
        # Change local_node_fields list to a set
        local_node_fields = set(local_node_fields)
        # Union with terminal_fields to get node_fields
        node_fields = local_node_fields.union(self.data["terminal_fields"])
        
        # Find node collapses of the form
        #   instanceVar->nodeMember1 = ... = instanceVar->nodeMember2
        #   instanceVar->nodeMember1 = ... = 0
        # Replace with 
        #   V(node1, node2) <+ 0
        #   V(node1) <+ 0
        # We abuse the C AST here and create an Assignment node with the <+ 
        # assignment operator. We also abuse ID nodes to create IDs of the form 
        # V(a) and V(a, b). 
        for node, placement, _ in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
            isinstance(node.lvalue, c_ast.StructRef) and 
            node.lvalue.name.name == instance_var and
            node.lvalue.field.name in node_fields
        ):
            if (
                isinstance(node.rvalue, c_ast.StructRef) and 
                node.rvalue.name.name == instance_var and
                node.rvalue.field.name in node_fields
            ):  
                if self.debug>0:
                    print("  Node collapse found:", node.lvalue.field.name, node.rvalue.field.name)
                placement.replace(
                    c_ast.Assignment("<+", 
                        c_ast.ID(
                            "V("+self.data["node_field_to_va"][node.lvalue.field.name]+", "+
                            self.data["node_field_to_va"][node.rvalue.field.name]+")"
                        ), 
                        c_ast.Constant("int", "0")
                    )
                )
                
            elif (
                isinstance(node.rvalue, c_ast.Constant) and 
                node.rvalue.type == "int" and
                evaluate.eval_const(node.rvalue) == 0
            ):
                if self.debug>0:
                    print("  Node-ground collapse found:", node.lvalue.field.name)
                placement.replace(
                    c_ast.Assignment("<+", 
                        c_ast.ID(
                            "V("+self.data["node_field_to_va"][node.lvalue.field.name]+")"
                        ), 
                        c_ast.Constant("int", "0")
                    )
                )
        
        # In if statements look for conditions of the form 
        #   instanceVar->internalNodeMember == 0
        # Such ifs check if an internal node is already created 
        # because in a new instance all fields are 0 due to calloc(). 
        # These ifs wrap internal node creation code to make sure 
        # the node is created only once. 
        # Replace condition with 1 (always true) so that the code 
        # creating the node will always be "run" in Verilog-A model. 
        for (node, placement, hist) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            for (comp, comp_p, _) in Hierarchy(Placement(node, "cond")).matches(
                lambda comp: isinstance(comp, c_ast.BinaryOp) and
                comp.op == "==" and 
                isinstance(comp.left, c_ast.StructRef) and
                comp.left.name.name == instance_var and 
                (
                    comp.left.field.name in local_node_fields or 
                    comp.left.field.name in local_flow_node_fields
                ) and
                isinstance(comp.right, c_ast.Constant) and 
                evaluate.eval_const(comp.right) == 0
            ):  
                if self.debug>0:
                    print("  Replacing internal node existence check for", comp.left.field.name)
                comp_p.replace(c_ast.Constant("int", "1"))

        # In if statements look for conditions of the form 
        #   instanceVar->terminalMember == -1
        #   instanceVar->terminalMember < 0
        # Such ifs check if a terminal is connected. Unconnected terminals are 
        # set to -1 or some negative value. 
        # replace condition with (!$port_connnected(terminal)). 
        # We abuse ID nodes for creating an ID of the form 
        # (!$port_connnected(terminal)). 
        for (node, placement, hist) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            for (comp, comp_p, _) in Hierarchy(Placement(node, "cond")).matches(
                lambda node: isinstance(node, c_ast.BinaryOp) and
                (
                    (
                        node.op == "==" and 
                        isinstance(node.left, c_ast.StructRef) and
                        node.left.name.name == instance_var and 
                        node.left.field.name in self.data["terminal_fields"] and
                        isinstance(node.right, c_ast.Constant) and 
                        evaluate.eval_const(node.right) == -1
                    ) or (
                        node.op == "<" and 
                        isinstance(node.left, c_ast.StructRef) and
                        node.left.name.name == instance_var and 
                        node.left.field.name in self.data["terminal_fields"] and
                        isinstance(node.right, c_ast.Constant) and 
                        evaluate.eval_const(node.right) == 0
                    )
                )
            ):
                if self.debug>0:
                    print("  Replacing terminal connected check for", node.left.field.name)
                comp_p.replace(c_ast.ID("(!$port_connected("+self.data["node_field_to_va"][node.left.field.name]+"))"))

        # Register internal nodes, remove instance internal node field from namespace 
        # Add internal nodes to C namespace and Verilog-A namespace
        # Check for conflict, panic on conflict. 
        for p in local_node_fields:
            vanode = self.data["node_field_to_va"][p]
            if self._c_add("node", vanode, { "type": "node" }) is None:
                # If vanode is a terminal, everything is OK, else this is an error
                if vanode not in self.cfg["terminals"]:
                    raise Exception("Internal node "+vanode+" conflicts with an existing node.")
            else:
                # This is an actual internal node
                self._va_add("node", vanode)
                # Remove instance field belonging to node
                self._c_remove("inst", p)
        
        # Remove assignments to non-existent fields
        transform.nonexistent_field_reduction(setup_func, self.cname["inst"], self.cname["mod"], instance_var, model_var)

        # Process ignored local variables
        self._ignore_locals("setup", setup_func)

        # Remove unused locals
        self._unused_locals("setup", setup_func)

        # Translate variables 
        xlat = self._variable_translator()

        transform.StructRefTranslator(
            { model_var: "model", instance_var: "instance", in_ckt_var: "circuit" }, 
            xlat
        )(setup_func)
        
        # Translate output 
        self._process_messages(setup_func)

        # Check if labels are reachable
        self._check_label_reachability(setup_func)

        if self.has_goto(setup_func):
            print(compiler.dump_c(setup_func))
            raise Exception("Unhandled goto found in setup function.")
        
        # Cleanup
        self._remove_labels(setup_func)
        self._cleanup_statements(setup_func)

        # Ground unconnected terminals
        # Abuse ID node for $port_connected(name) and V(name). 
        # Abuse assignment for <+. 
        if "ground_unconnected_terminals" in self.cfg:
            for name in self.cfg["ground_unconnected_terminals"]:
                setup_func.body.block_items.append(
                    c_ast.If(
                        c_ast.UnaryOp("!", c_ast.ID("$port_connected("+name+")")), 
                        c_ast.Assignment(
                            "<+",
                            c_ast.ID("V("+name+")"), 
                            c_ast.Constant("int", "0")
                        ), 
                        None
                    )
                )

        if self.cfg.get("output_preprocessed_code", False):
            print(compiler.dump_c(setup_func))
        
