from pprint import pprint
from pycparser import c_generator, c_ast

from .astlib import *
from .compiler import *
from . import transform, compiler, evaluate

class SetupMixin:
    def process_setup(self):
        if self.debug>0:
            print("Processing device setup")

        # Setup function
        ast = self.data["ast"]["devsetup"]
        setup_func = func_def(ast, self.cfg["setup_func"])
        in_model_var = setup_func.decl.type.args.params[1].name
        in_ckt_var = setup_func.decl.type.args.params[2].name
        in_states_var = setup_func.decl.type.args.params[3].name

        # Initial if folding
        transform.fold_ifs(setup_func, self.cfg["initial_if_folding"], None)

        # Apply tree patches
        self._apply_tree_patches(self.data["tpatches"]["devsetup"], setup_func)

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
        transform.ignored_reduction(setup_func, self.data["iptab"], self.data["mptab"], instance_var, model_var)

        # Translate cp_getvar
        self._translate_getvar(setup_func)

        # Process local declarations
        self._process_local_declarations(setup_func, "setup")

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
        
        # Eliminate matrix allocations, collect matrix entries
        # matrix_map is a dictionary with entry field as key and 
        # tuples of the form (node1_field, node2_field) as value. 
        matrix_map = {}
        for (node, placement, _) in Hierarchy(setup_func).matches(
            lambda node: isinstance(node, c_ast.If) 
        ):
            # Find .. = SMPmakeElt(...)
            for (nfunc, pfunc, _) in Hierarchy(node.cond).matches(
                lambda node: isinstance(node, c_ast.FuncCall) and
                isinstance(node.name, c_ast.ID) and 
                node.name.name == "SMPmakeElt"
            ):
                # Extract nodes and matrix entry
                n1 = nfunc.args.exprs[1].field.name
                n2 = nfunc.args.exprs[2].field.name
                mptr = pfunc.parent.lvalue.field.name
                matrix_map[mptr] = (n1, n2)
                placement.replace(c_ast.EmptyStatement())
                if self.debug>0:
                    print("  Found matrix entry", mptr, ":", n1, n2)
        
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
                        node.op == "==" and 
                        isinstance(node.left, c_ast.StructRef) and
                        node.left.name.name == instance_var and 
                node.left.field.name in local_node_fields and
                        isinstance(node.right, c_ast.Constant) and 
                        evaluate.eval_const(node.right) == 0
            ):  
                if self.debug>0:
                    print("  Replacing internal node existence check for", node.left.field.name)
                comp_p.replace(c_ast.Constant("int", "1"))

        # Translate variables 
        xlat = self._variable_translator()
        transform.StructRefTranslator(
            { model_var: "model", instance_var: "instance", in_ckt_var: "circuit" }, 
            xlat
        )(setup_func)
        
        # Translate output 
        self._process_messages(setup_func)
        
        # Cleanup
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
