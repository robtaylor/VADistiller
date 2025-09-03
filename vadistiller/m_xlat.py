# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
import copy
from pycparser import c_ast

from .astlib import *
from . import compiler, evaluate, transform

class TranslationMixin:
    def _variable_translator(self):
        """
        Prepare a variable translator dictionary. 

        The following keys are used:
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

    def _translate_getvar(self, ast, cname, var_rename=False):
        """
        Translate calls to cp_getvar()

        Find 
        if (!cp_getvar(name, _, &var, _)) var = default;
        Translate to 
        var = $simparam(name, default);

        *cname* is the C namespace where the corresponding constant 
        will be created. 

        If *var_rename* is True and the cp_getvar call is translated into 
        a global constant the C variable to which the cp_getvar is assigned 
        is renamed to the global constant name in the whole *ast*. This 
        feature is used when translating cp_getvar calls in parameter 
        getters and setters. The cp_getvar call is removed. 
        
        Record all observed cp_ variables and the corresponding 
        C namespace in data["cp_vars"]. 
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

            varname = var.name

            # Do not register in C namespace, there is a local variable declared for 
            # holding the retrieved value. 

            # Get type (based on default)
            dfl_const = evaluate.eval_const(dfl)
            if isinstance(dfl_const, str):
                ty = "string"
            else:
                ty = "double"
            cstr = dfl.value

            # Get translation (by default use manually specified translation)
            const_name, xl = self.cfg["cp_var_translate"][varname]

            if xl is None:
                # No manually specified translation, use default translation 
                # Abuse C AST ID
                xl = "$simparam(\""+varname+"\", "+cstr+")"
            
            if const_name is None:
                # Translate immediately into
                # var_name = translation
                rhs = xl
            else:
                # Translate into constant
                # Add constant to namespace
                if const_name in self.cname[cname]:
                    # Check for constant redefinition
                    if self.cname[cname][const_name]["verbatim"] != xl:
                        raise Exception("Redefinition of constant "+const_name)
                    vaname = self.cname[cname][const_name]["vaname"]
                else:
                    # Register it
                    tag = self._c_add(cname, const_name, { "type": ty, "verbatim": xl })
                    if tag is None:
                        raise Exception("Failed to register cp variable "+const_name+" in "+cname)
                    # Register vaname
                    vaname = self._va_add(cname, tag)

                rhs = vaname

            if const_name is not None and var_rename:
                # Remove cp_getvar call
                placement.replace(c_ast.EmptyStatement())
                # Rename variable from cp_getvar call into global constant name
                for node, placement, _ in Hierarchy(ast).matches(
                    lambda node: isinstance(node, c_ast.ID) and 
                    node.name == varname
                ):
                    placement.replace(c_ast.ID(vaname))
            else:
                # Abuse C AST for translation
                placement.replace(
                    c_ast.Assignment("=", var, c_ast.ID(rhs))
                )

            # Add to dictionary of observed cp_ variables 
            if (
                (varname, cname) in self.data["cp_vars"] and
                self.data["cp_vars"][(varname, cname)] != xl
            ): 
                raise Exception("Redefinition of cp variable "+varname)

            self.data["cp_vars"].add((varname, cname))

    def _translate_ckt_simparam(self, ast, ckt_var, cname):
        """
        Translate ckt structure members to $simparam calls. 

        The name of the ckt structure variable is given by *ckt_var*. 

        *cname* is the namespace where the constant will be registered. 

        Records all observed structure field names and the corresponding 
        C namespace in data["ckt_members"]. 
        """
        xlat = {}

        # Map from member -> C namespace name
        cname_map = {}
        
        # We are going to abuse C AST identifiers for Verilog-A function calls
        for member, tup in self.cfg["ckt_member_translate"].items():
            const_name, xl = tup[:2]
            use_cname = cname
            if len(tup)>2:
                use_cname = tup[2]
            if const_name is None:
                xlat[("circuit", member)] = xl
            else: 
                if const_name in self.cname[use_cname]:
                    # Exists, check for constant redefinition
                    if self.cname[use_cname][const_name]["verbatim"] != xl:
                        raise Exception("Redefinition of constant "+const_name)
                    vaname = self.cname[use_cname][const_name]["vaname"]
                else:
                    # Register it
                    tag = self._c_add(use_cname, const_name, { "type": "double", "verbatim": xl })
                    if tag is None:
                        raise Exception("Failed to register ckt member "+member+" in "+use_cname)
                    # Register vaname
                    vaname = self._va_add(use_cname, tag)
                
                xlat[("circuit", member)] = vaname
                cname_map[member] = use_cname
        
        # Translate into vaname (stored in variable) or xl (not stored)
        xl = transform.StructRefTranslator(
            { ckt_var: "circuit" }, 
            xlat
        )
        xl(ast)
        
        for _, member in xl.encountered:
            used_cname = cname_map.get(member, None)
            self.data["ckt_members"].add((member, used_cname))

    def _state_access_pattern(self, ckt_var, instance_var, ndx, state_def, explicit_zero=False):
        """
        Constructs a pattern for finding read/write access to a state 
        with index *ndx* and state definition *state_def* 
        (see details on self.data["state_defs"]). 

        *ckt_var* and *instance_var* are the circuit structure variable 
        and the instance structure variable. 

        If *explicit_zero* is True an explicit +0 is added for the state 
        with index 0. 
        """
        if self.cfg["style"] == "ngspice":
            return compiler.ccex(
                "*("+ckt_var+"->CKTstates[0] + "+instance_var+"->gen.GENstate"+
                ("+"+str(ndx) if ndx>0 or explicit_zero else "")+
                ")"
            )
        else:
            _, raw_code = state_def
            return compiler.ccex("*("+ckt_var+"->CKTstates[0] + "+instance_var+"->"+raw_code+")")
        

    def _translate_states(self, ast, ckt_var, instance_var):
        """
        Translate named states to local variables. 

        The name of the ckt structure variable is given by *ckt_var*. 

        The name of the instance structure variable is given by 
        *instance_var*. 
        """
        # Go through all registered states, replace all references to a state
        # with its VA name. 
        for name, data in self.cname["state"].items():
            nsname = self.cname["state"][name]["vaname"]
            ndx = data["index"]
            state_def = self.data["state_defs"][ndx]
            pat = self._state_access_pattern(ckt_var, instance_var, ndx, state_def)
            for _, placement, _ in Hierarchy(ast).matches(node=pat):
                placement.replace(c_ast.ID(nsname))
            # Handle explicit zero
            if ndx==0:
                pat = self._state_access_pattern(ckt_var, instance_var, ndx, state_def, True)
                for _, placement, _ in Hierarchy(ast).matches(node=pat):
                    placement.replace(c_ast.ID(nsname))

        return None
    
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

    # Translate text placeholders for namespace variables
    # [#category,field#] or [#category,block_index,field#]
    def _translate_to_ns(self, frag):
        """
        Translate placeholders in Verilog-A code (text) *frag* into 
        Verilog-A namespace members. The following placeholders 
        are supported:
        * [#namespace,name#] .. look in self.cname under key namespace
          for name. Used for ordinary C namespace members. 
        * [#namespace,index,name#] .. look in self.vanames under key 
          namespace for (name, index). Used for local variables in 
          C namespace where index is the block index. 

        Members of the ckt structure should be accesses via namespaces 
        const (global constants, used in DEVsetup() and DEVtemp()) and 
        lconst (evaluation constants used in DEVload() and DEVnoise()). 
        
        Returns the text where placeholders are replaced with Verilog-A
        namespace members. 
        """
        # Regular expression for matching placeholders
        pat = re.compile(r"\[#[_a-zA-Z0-9\,]+#\]", re.MULTILINE)
        while True:
            m = re.search(pat, frag)
            # If not found we replaced all occurrences
            if m is None:
                break

            # Found it, get string and split it at commas
            sub = m.string[m.start():m.end()][2:-2]
            args = sub.split(",")
            
            # Two arguments (namespace, name)
            if len(args)==2:
                cname, name = args
                ndx = None
                spec = (cname, name)
            elif len(args)==3:
                cname, ndx, name = args
                ndx = int(ndx)
                spec = (cname, (name, ndx))
            else:
                raise Exception("Placeholder "+sub+" has incorrect format")
            
            if cname not in self.cname:
                raise Exception("Namespace "+cname+" not found")
            
            # Check for replacement spec
            if spec in self.cname_replacements:
                spec = self.cname_replacements[spec]
            elif spec in self.cname_replacements_flags:
                spec = self.cname_replacements_flags[spec]
            
            # Get cname and key
            cname, key = spec

            # Get VA name
            if key not in self.cname[cname]:
                raise Exception("Key "+str(key)+" not found in namespace "+cname)
            nsname = self.cname[cname][key]["vaname"]

            frag = m.string[:m.start()] + nsname + m.string[m.end():]

        return frag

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
        If *fact* is an integer 
          * If  1, it is omitted. 
          * If -1 it produces an unary - operation. 
          * Otherwise a binary * with the *fact* is produced.
        Otherwise fact is considered to be an AST. 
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
        elif isinstance(fact, int):
            if fact==-1:
                term = c_ast.UnaryOp("-", term)
            elif fact!=1:
                term = c_ast.BinaryOp("*",  c_ast.Constant("double", str(fact)), term)
            else:
                # fact=1 is omitted
                pass
        else:
            # AST
            term = c_ast.BinaryOp("*", copy.deepcopy(fact), term)
        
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

    def add_funcdef(self, funcdef, opaque_args={}):
        """
        Translates function definition *funcdef* so that it can be dumped 
        in Verilog-A. 

        Only int, double, int*, and double* are allowed as input types. 
        Return type can be void, int, or double. 

        Simple pointer arguments (int*, double*) are treated as inout 
        Verilog-A arguments. 

        *opaque_args* lists the argument names that should be made opaque
        to the caller, i.e. if they are out or inout they are renamed and 
        copied to local variables. It is a dictionary with original name 
        as key and new name (renamed argument name) as value. 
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

        # Check arguments, collect arguments passed by reference, rename opaque args
        refargs = set()
        ty_map = {}
        for ndx, arg in enumerate(funcdef.decl.type.args.params):
            if (
                isinstance(arg.type, c_ast.TypeDecl) and
                isinstance(arg.type.type, c_ast.IdentifierType) and
                len(arg.type.type.names)==1 and
                arg.type.type.names[0] in [ "int", "double" ]
            ):
                # int or double
                if arg.name in opaque_args:
                    nn = arg.name
                    ty_map[nn] = arg.type.type.names[0]
                    arg.name = opaque_args[nn]
                    arg.type.declname = opaque_args[nn]
                
            elif (
                isinstance(arg.type, c_ast.PtrDecl) and
                isinstance(arg.type.type, c_ast.TypeDecl) and
                isinstance(arg.type.type.type, c_ast.IdentifierType) and
                len(arg.type.type.type.names)==1 and
                arg.type.type.type.names[0] in [ "int", "double" ]
            ):
                # int* or double*
                refargs.add(arg.type.type.declname)

                if arg.name in opaque_args:
                    nn = arg.name
                    ty_map[nn] = arg.type.type.type.names[0]
                    arg.name = opaque_args[nn]
                    arg.type.type.declname = opaque_args[nn]
            else:
                print(arg.type.type)
                raise Exception("Argument "+str(ndx+1)+" of function "+funcname+" cannot be handled.")
        
        # Now create local variables for opaque args and initialize them
        op_locals = []
        decls = []
        for name, new_name in opaque_args.items():
            op_locals.append(
                c_ast.Assignment("=", c_ast.ID(name), c_ast.ID(opaque_args[name]))
            )
            decls.append((name, ty_map[name]))

        # Remove dereferencing of arguments passed by reference
        for node, placement, _ in Hierarchy(funcdef).matches(
            lambda node: isinstance(node, c_ast.UnaryOp) and 
            isinstance(node.expr, c_ast.ID) and
            node.expr.name in refargs
        ):
            placement.replace(node.expr)

        # Transform messages
        self._process_messages(funcdef)

        # Extract declarations from body
        # Replace them with initializations or empty statements
        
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
        self._cleanup_statements(funcdef, keep_return=True)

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
        processed = set()
        while True:
            changed = False
            node, placement, history = Hierarchy(funcdef.body).first(
                lambda node: (
                    isinstance(node, c_ast.If) and
                    node.iffalse is None
                    and node not in processed
                )
            )
            
            # Found one that was not processed yet
            if node is not None:
                # Check last statement in if branch
                pnode = placement.parent
                if (
                    isinstance(node.iftrue, c_ast.Compound) and
                    len(node.iftrue.block_items)>0 and
                    isinstance(node.iftrue.block_items[-1], c_ast.Return) and 
                    isinstance(pnode, c_ast.Compound)
                ):
                    # Add else branch with everything that follows if
                    eblk = pnode.block_items[placement.ndx+1:]
                    node.iffalse = c_ast.Compound(eblk)
                    pnode.block_items = pnode.block_items[:placement.ndx+1]
                    processed.add(node)
                    changed = True
            
            # No more ifs to process
            if not changed:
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

        # Check if labels are reachable
        self._check_label_reachability(funcdef)

        if self.has_goto(funcdef):
            print(compiler.dump_c(funcdef))
            raise Exception("Unhandled goto found in function "+funcname)

        # Cleanup
        self._remove_labels(funcdef)
        self._cleanup_statements(funcdef, keep_return=True)

        # Add opaque arg declarations
        funcdef.body.block_items = op_locals + funcdef.body.block_items

        # Compact
        transform.compact(funcdef)
        
        # Add to list
        self.data["func_defs"].append((funcdef, decls))

    def _ignore_locals(self, cname, ast):
        """
        Ignores local variables matching patterns in cfg["ignore"][*cname*] 
        in *ast*. All assignments to matching local variables are removed. 
        """
        if self.debug:
            print("  Removing ignored local variables in namespace", cname)
        patterns = self.cfg["ignore"].get(cname, [])
        removed = set()
        for (vname, ndx), data in self.cname[cname].items():
            if any([ p.match(vname) if not isinstance(p, tuple) else p[0].match(vname) and p[1]==ndx for p in patterns ]):
                removed.add(data["vaname"])
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
            node.op == "=" and 
            isinstance(node.lvalue, c_ast.ID) and 
            node.lvalue.name in removed
        ):
            p.replace(c_ast.EmptyStatement())

        for vaname in removed:
            self._va_remove(vaname)

    def _unused_locals(self, cname, ast):
        """
        Find unused local variables and remove their declarations.  
        """
        candidates = { v["vaname"]: v.get("nuse", 0) for k, v in self.cname[cname].items() }

        # Look for identifiers, count occurences
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.ID)
        ):
            if n.name in candidates:
                candidates[n.name] +=1
        
        # Names to remove
        if self.debug:
            print("  Removing unused local variables")

        for n in [n for n, c in candidates.items() if c==0]:
            self._va_remove(n)
        
    def _ignore_states(self, ast, ckt_var, instance_var):
        """
        Ignores states matching patterns in cfg["ignore"]["state"] 
        in *ast*. All assignments to matching states are removed. 
        Their definitions are listed in self.data["ignored_states"]. 
        
        The name of the ckt structure variable is given by *ckt_var*. 

        The name of the instance structure variable is given by 
        *instance_var*. 
        """
        # Go through all ignored states, replace all assignments to them
        # with an empty statement. 
        for ndx, state_def in self.data["ignored_states"].items():
            pat = self._state_access_pattern(ckt_var, instance_var, ndx, state_def)
            pat = c_ast.Assignment("=", pat, c_ast.ID("_"))
            for _, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
                placement.replace(c_ast.EmptyStatement())
        
    def scalarize_indexed_array_assignments(self, ast):
        """
        Converts a[i]=... into
        if i==0 a[0]=... else if i==1 a[1]=... ...

        Looks 
        """
        pat = compiler.ccblk("_[_] = _;")
        for n, p, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            var = n.lvalue.name.name
            ndx_expr = n.lvalue.subscript
            rvalue = n.rvalue

            cname, key = self.vanames[var]
            cn = self.cname[cname]
            info = cn[key]
            dim = info["dim"]
            
            chain = None
            last_if = None
            for ii in range(dim):
                ifnode = c_ast.If(
                    c_ast.BinaryOp(
                        "==", 
                        copy.deepcopy(ndx_expr), 
                        c_ast.Constant("int", str(ii))
                    ), 
                    c_ast.Assignment(
                        "=", 
                        c_ast.ID(var+"_"+str(ii)), 
                        copy.deepcopy(rvalue)
                    ), 
                    None
                )
                if chain is None:
                    chain = ifnode
                else:
                    last_if.iffalse = ifnode
                last_if = ifnode

            p.replace(chain)
