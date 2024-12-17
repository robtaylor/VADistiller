import re
from pycparser import c_ast

from .astlib import *
from . import compiler, evaluate, transform

class TranslationMixin:
    def _variable_translator(self):
        """
        Prepare a variable translator dictionary. 

        The following keys are used:
        * ("circuit", field_name)  .. translation of ckt members
        gmin, tnom, temp, epsmin, and reltol
        * ("instance", field_name) .. translation of instance structure members
        * ("model", field_name)    .. translation of model structure members
        """
        xlat = {}
        
        # We are going to abuse C AST identifiers for Verilog-A function calls
        
        # Instance and model structure field entries
        for name, data in self.cname["inst"].items():
            # Get Verilog-A name, set up xlat
            xlat[("instance", name)] = data["vaname"]
        
        for name, data in self.cname["mod"].items():
            # Get Verilog-A name, set up xlat
            xlat[("model", name)] = data["vaname"]

        # Translators for constant parameters (TODO)
        # constant_instance_params, constant_model_params in config
        
        # Translate ckt members
        # Should be $simparam("gmin")+$simparam("gdev")
        # VACASK sets $simparam("gmin") to gmin+gdev and
        #             $simparam("gdev") to gdev
        # so $simparam("gmin") will be fine
        xlat[("circuit", "CKTgmin")] = '$simparam("gmin")'
        # CKTnomTemp is in K, but Verilog-A $simparam("tnom") is in degrees Celsius
        xlat[("circuit", "CKTnomTemp")] = '($simparam("tnom")+273.15)'
        # CKTtemp and $temperature are both in K
        xlat[("circuit", "CKTtemp")] = '$temperature'
        # NGSpice epsmin and reltol options
        xlat[("circuit", "CKTepsmin")] = '$simparam("CKTepsmin", 1e-28)'
        xlat[("circuit", "CKTreltol")] = '$simparam("reltol", 1e-9)'
        
        return xlat

    def _cleanup_statements(self, ast, keep_return=False):
        """
        Clean up function body before translation. 
        """
        # Remove declarations other that int, double
        transform.remove_non_va_declarations(ast)

        # Compact blocks
        transform.compact(ast)

        # Remove (goto) labels
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label)
        ):
            placement.replace(node.stmt)
        
        # Remove return OK at the end of body
        if not keep_return:
            if (
                isinstance(ast, c_ast.FuncDef) and
                isinstance(ast.body, c_ast.Compound) and
                isinstance(ast.body.block_items[-1], c_ast.Return) and
                isinstance(ast.body.block_items[-1].expr, c_ast.Constant) and
                ast.body.block_items[-1].expr.type=="int" and
                evaluate.eval_const(ast.body.block_items[-1].expr) == self.code2pflag["OK"]
            ): 
                ast.body.block_items[-1] = c_ast.EmptyStatement()

        # Remaining returns should get converted into messages, like $abort(). 
        # If anything remains, a panic will happen and the user will have to 
        # clean up manually. 

        # Remove statements that are casts to (void)
        pat = compiler.ccex("(void)_")
        for _, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            if isinstance(placement.parent, c_ast.Compound):
                placement.replace(c_ast.EmptyStatement())

        # Compact blocks
        transform.compact(ast)

    def _translate_getvar(self, ast):
        """
        Translate calls to cp_getvar()

        Find 
        if (!cp_getvar(name, _, &var, _)) var = default;
        Translate to 
        var = $simparam(name, default);

        Record all observed cp_ variables and their defaults 
        in data["cp_vars"]. 
        """
        pat = compiler.ccblk("if (!cp_getvar(_, _, &_, _)) _;")
        while True:
            placement, _ = find_subblock(ast, pat, wildcard="_")
            if placement is None:
                break

            node = placement.node()
            
            # func call
            fcall = node.cond.expr
            
            # Constant param name
            param_name = fcall.args.exprs[0]
            
            # Variable ID
            var = fcall.args.exprs[2].expr
            
            # Default expression
            if isinstance(node.iftrue, c_ast.Compound):
                stmt = node.iftrue.block_items[0]
            else:
                stmt = node.iftrue
            dfl = stmt.rvalue

            # Translate to $simparam
            varname = var.name
            simpar = self.cfg["cp_var_translate"][varname]

            # Abuse C AST for $simparam()
            placement.replace(
                c_ast.Assignment("=", var, 
                    c_ast.FuncCall(
                        c_ast.ID("$simparam"), 
                        c_ast.ExprList([
                            c_ast.Constant("string", '"'+simpar+'"'), dfl
                        ])
                    )
                )
            )

            # Add to list of observed cp_ variables 
            self.data["cp_vars"][varname] = dfl

    def _translate_ckt_simparam(self, ast, ckt_var):
        """
        Translate ckt structure members to $simparam calls. 

        The name of the ckt structure variable is given by *ckt_var*. 

        Records all observed structure field names in data["ckt_members"]. 
        """
        xlat = {}
        
        # We are going to abuse C AST identifiers for Verilog-A function calls
        for member, xl in self.cfg["ckt_member_translate"].items():
            xlat[("circuit", member)] = xl
        
        xl = transform.StructRefTranslator(
            { ckt_var: "circuit" }, 
            xlat
        )
        xl(ast)

        for _, member in xl.encountered:
            self.data["ckt_members"].add(member)

    def _translate_states(self, ast, ckt_var, instance_var):
        """
        Translate named states to local variables. 

        The name of the ckt structure variable is given by *ckt_var*. 

        The name of the instance structure variable is given by 
        *instance_var*. 
        """
        ignored_patterns = []
        if self.cfg["style"] == "ngspice":
            # Ngspice style
            for name, data in self.cname["state"].items():
                ndx = data["index"]
                _, raw_code = self.data["state_defs"][ndx]
                # raw_code is ignored in case of Ngspice
                # Build a pattern for finding all references to a state named *name*
                pat = compiler.ccex(
                    "*("+ckt_var+"->CKTstates[0] + "+instance_var+"->gen.GENstate"+
                    ("+"+str(ndx) if ndx>0 else "")+
                    ")"
                )
                if "vaname" not in self.cname["state"][name]:
                    # If a state is not mapped to Verilog-A namespace it is ignored
                    # Nothing to do, just add it to the ignored patterns list. 
                    ignored_patterns.append(pat)
                    continue
                # Get Verilog-A namespace name
                nsname = self.cname["state"][name]["vaname"]
                # Replace all references to state with nsname
                for _, placement, _ in Hierarchy(ast).matches(node=pat):
                    placement.replace(c_ast.ID(nsname))
        else:
            # SPICE3 style
            for name, data in self.cname["state"].items():
                ndx = data["index"]
                _, raw_code = self.data["state_defs"][ndx]
                # Build pattern
                pat = compiler.ccex("*("+ckt_var+"->CKTstates[0] + "+instance_var+"->"+raw_code+")")
                if "vaname" not in self.cname["state"][name]:
                    # Ignored state
                    ignored_patterns.append(pat)
                    continue
                # Get Verilog-A namespace name
                nsname = self.cname["state"][name]["vaname"]
                # Replace all references to state with nsname 
                for _, placement, _ in Hierarchy(ast).matches(node=pat):
                    placement.replace(c_ast.ID(nsname))

        # Remove assignments to ignored states
        # Hopefully there are no references to ignored state
        # If there are any left, an error will occur when Verilog-A code is dumped. 
        for pat in ignored_patterns:
            for node, placement, _ in Hierarchy(ast).matches(
                lambda node: isinstance(node, c_ast.Assignment)
            ):
                if astlib.compare_nodes(node.lvalue, pat):
                    placement.replace(c_ast.EmptyStatement())
    
    def _translate_inputs(self, ast, ckt_var, instance_var):
        """
        Translate input statements into V(a,b) and V(a). 

        *ckt_var* is the circuit structure variable. 

        *instance_var* is the instance structure variable. 
        """
        # Find input statements, use pattern with wildcards
        # node - node
        pat = compiler.ccex(
            "(*("+ckt_var+"->CKTrhsOld + "+instance_var+"->_)) - (*("+
            ckt_var+"->CKTrhsOld + "+instance_var+"->_))"
        )
        for node, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            placement.replace(
                self._column_accessor(
                    node.left.expr.right.field.name, 
                    node.right.expr.right.field.name
                )
            )

        # node, flow node
        pat = compiler.ccex(
            "(*("+ckt_var+"->CKTrhsOld + "+instance_var+"->_))"
        )
        for node, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            placement.replace(
                self._column_accessor(node.expr.right.field.name)
            )


    def _make_state_access_ast(self, ckt_var, instance_var, ndx):
        """
        Create AST corresponding to state access. Circuit structure 
        is in *ckt_var*, instance object is in *instance_var*, and 
        the index of the state is *ndx*. 
        """
        if self.cfg["style"] == "ngspice":
            return compiler.ccex(
                "*("+ckt_var+"->CKTstates[0] + "+instance_var+"->gen.GENstate"+
                ("+"+str(ndx) if ndx>0 else "")+
                ")"
            )
        else:
            return compiler.ccex(
                "*("+ckt_var+"->CKTstates[0] + "+instance_var+"->"+self.data["state_field_name"]+
                ("+"+str(ndx) if ndx>0 else "")+
                ")"
            )

    def _column_accessor(self, col1, col2=None, fact=None):
        """
        Returns a column accessor for the unknown corresponding to 
        instance struct field given by *col1*. 

        If *col2* is given returns a voltage difference accessor. 

        If *fact* is not None the term is scaled by *fact*. 
        If *fact* is a string it results in an identifier. 
        Otherwise it is considered to be a double number. 
        If number is 1, it is omitted. 
        If number is -1 it produces an unary - operation. 
        Otherwise a binary * with the *fact* is produced.
        """
        if col2 is not None:
            # Voltage difference, both columns must be voltages
            term = c_ast.FuncCall(c_ast.ID("V"), c_ast.ExprList([
                    c_ast.ID(self.data["node_field_to_va"][col1]), 
                    c_ast.ID(self.data["node_field_to_va"][col2])
                ])
            )
        elif col1 in self.data["node_field_to_va"]:
            # Single-ended voltage
            term = c_ast.FuncCall(c_ast.ID("V"), c_ast.ExprList([
                    c_ast.ID(self.data["node_field_to_va"][col1])
                ])
            )
        else:
            # Branch current
            br, _, _ = self.data["flow_node_fields"][col1]
            term = c_ast.FuncCall(c_ast.ID("I"), c_ast.ExprList([
                    c_ast.ID(br)
                ])
            )
        
        if fact is None:
            return term
        
        if isinstance(fact, str):
            term = c_ast.BinaryOp("*", c_ast.ID(fact), term)
        elif fact==-1:
            term = c_ast.UnaryOp("-", term)
        elif fact!=1:
            term = c_ast.BinaryOp("*",  c_ast.Constant("double", str(fact)), term)

        return term

    def _row_accessor(self, row):
        """
        Returns a row accessor for the unknown corresponding to 
        instance struct field given by *row*. 
        """
        if row in self.data["node_field_to_va"]:
            # Voltage node contribution
            return c_ast.FuncCall(c_ast.ID("I"), c_ast.ExprList([
                    c_ast.ID(self.data["node_field_to_va"][row])
                ])
            )
        else:
            # Flow node contribution
            br, _, _ = self.data["flow_node_fields"][row]
            return c_ast.FuncCall(c_ast.ID("V"), c_ast.ExprList([
                    c_ast.ID(br)
                ])
            )

    def _extend_expr(self, expr, term, prepend=False):
        """
        Extend *expr* by adding *expr* and *term*. 

        If *expr* is None, creates a new expression. 

        Returns extended expression. 
        """
        if expr is None:
            return term
        
        if prepend:
            return c_ast.BinaryOp("+",  term, expr)
        else:
            return c_ast.BinaryOp("+",  expr, term)

    def add_funcdef(self, funcdef):
        """
        Translates function definition *funcdef* so that it can be dumped 
        in Verilog-A. 

        Only int and double are allowed as input and return types. 
        As return type void is also allowed. 
        """
        # Check return value
        funcname = funcdef.decl.type.type.declname
        if (
            not isinstance(funcdef.decl.type, c_ast.FuncDecl) or
            not isinstance(funcdef.decl.type.type, c_ast.TypeDecl) or 
            not isinstance(funcdef.decl.type.type.type, c_ast.IdentifierType) or 
            funcdef.decl.type.type.type.names[0] not in [ "int", "double", "void" ]
        ):  
            print(funcdef.decl.type)
            raise Exception(str(funcdef.coord)+" : return type of "+funcname+" can be int, double, or void")

        # Check arguments
        for ndx, arg in enumerate(funcdef.decl.type.args.params):
            if (
                not isinstance(arg.type.type, c_ast.IdentifierType)
                or len(arg.type.type.names)!=1 or 
                arg.type.type.names[0] not in [ "int", "double" ]
            ):
                print(arg.type.type)
                raise Exception("Argument "+str(ndx+1)+" of function "+funcname+" cannot be handled.")

        # Transform messages
        self._process_messages(funcdef)

        # Extract declarations from body
        # Replace them with initializations or empty statements
        decls = []
        for node, placement, _ in Hierarchy(funcdef.body).matches(
            lambda node: isinstance(node, c_ast.Decl)
        ):
            name = node.name
            if (
                len(node.type.type.names)!=1 or
                node.type.type.names[0] not in [ "int", "double" ]
            ):
                print(arg.type.type)
                raise Exception("Declaration of "+name+" in function "+funcname+" is of unsupported type.")
            cty = node.type.type.names[0]
            decls.append((name, cty))
            
            if node.init is None:
                # No initialization, replace with empty statement
                placement.replace(c_ast.EmptyStatement())
            else:
                # Replace with assignment
                placement.replace(
                    c_ast.Assignment(
                        "=", c_ast.ID(name), 
                        node.init
                    )
                )

        # Simplify (will remove any remainig delaration)
        self._cleanup_statements(funcdef)

        # Preprocess return statements in compounds
        for node, placement, _ in Hierarchy(funcdef.body).matches(
            lambda node: isinstance(node, c_ast.Compound)
        ):
            # Find first return
            remndx = None
            for ii, stmt in enumerate(node.block_items):
                if isinstance(stmt, c_ast.Return):
                    # Remove everything after Return
                    remndx = ii
                    break
            if remndx is not None:
                node.block_items = node.block_items[:remndx+1]
        
        # If blocks without else branch with return as last statement
        # Put everything that follows in an else branch
        # TODO: this need further refinement
        while True:
            node, placement, history = Hierarchy(funcdef.body).first(
                lambda node: (
                    isinstance(node, c_ast.If) and
                    node.iffalse is None
                )
            )
            if node is not None:
                # Check last statement in if branch
                if (
                    isinstance(node.iftrue, c_ast.Compound) and
                    len(node.iftrue.block_items)>0 and
                    isinstance(node.iftrue.block_items[-1], c_ast.Return)
                ):
                    # Add else branch with everything that follows if
                    pnode = placement.parent
                    if isinstance(pnode, c_ast.Compound):
                        eblk = pnode.block_items[placement.ndx+1:]
                        node.iffalse = c_ast.Compound(eblk)
                        pnode.block_items = pnode.block_items[:placement.ndx+1]
            else:
                # No more ifs with return statements
                break

        # TODO: Check that after a return statement there is no other statement 
        # that could be executed

        # Replace return statements with assignments
        for node, placement, _ in Hierarchy(funcdef.body).matches(
            lambda node: isinstance(node, c_ast.Return)
        ):
            placement.replace(
                c_ast.Assignment("=", c_ast.ID(funcname), node.expr)
            )
        
        # Currently we do not handle block-local declarations

        # Cleanup
        self._cleanup_statements(funcdef, keep_return=True)

        # Add to list
        self.data["func_defs"].append((funcdef, decls))

