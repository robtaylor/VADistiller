# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast
import pprint

from .astlib import *
from .compiler import *
from . import evaluate, transform

class ParametersMixin:
    def process_parameters(self, tag_dev="dev", tag_set="param", tag_ask="ask", tag_mset="mparam", tag_mask="mask"):
        """
        *tag_dev* .. tag given to device definitions file at load. 
        *tag_set* .. tag given to device instance parameter setter file at load. 
        *tag_ask* .. tag given to device instance parameter getter file at load. 
        *tag_mset* .. tag given to device model parameter setter file at load. 
        *tag_ask* .. tag given to device model parameter getter file at load. 
        """
        
        if self.debug>0:
            print("Processing parameters")

        # dev.c - parameter lists and generic device definition
        ast = self.data["ast"][tag_dev]
        
        # Get parameter lists from dev.c
        (iptab_decl, placement, _) = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name==self.cfg["instance_params_table"]
        )
        if iptab_decl is None:
            raise Exception("Instance parameters table not found")          
        iptab = self._param_table(iptab_decl, self.cfg["instance_params_rename"])
        self.data["iptab"] = iptab
        
        (mptab_decl, placement, _) = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name==self.cfg["model_params_table"]
        )
        if mptab_decl is None:
            raise Exception("Model parameters table not found")
        mptab = self._param_table(mptab_decl, self.cfg["model_params_rename"])
        self.data["mptab"] = mptab

        # Build code->table index and name->table index translators
        ndx=0
        icode2index = {}
        iname2index = {}
        for p in iptab:
            # Aliases have the same code as the original
            # Prevent aliases from overriding originals
            # Original is the one that appears first
            if p["code"] not in icode2index:
                icode2index[p["code"]] = ndx
            iname2index[p["name"]] = ndx
            ndx +=1
        self.data["icode2index"] = icode2index
        self.data["iname2index"] = iname2index

        ndx=0
        mcode2index = {}
        mname2index = {}
        for p in mptab:
            # Aliases have the same code as the original
            # Prevent aliases from overriding originals
            # Original is the one that appears first
            if p["code"] not in mcode2index:
                mcode2index[p["code"]] = ndx
            mname2index[p["name"]] = ndx
            ndx +=1
        self.data["mcode2index"] = mcode2index
        self.data["mname2index"] = mname2index

        # Get instance and model structure name
        _, _, _, instance_struct_name = self.cfg["structures"]["inst"]
        _, _, _, model_struct_name = self.cfg["structures"]["mod"]
        
        # Process instance parameter setter function
        ast = self.data["ast"][tag_set]
        # Find setter function 
        func = func_def(ast, self.cfg["instance_param_write_func"])
        if func is None:
            raise Exception("Instance parameter write function not found.")
        # Translate cp_getvar
        self._translate_getvar(func, "const", var_rename=True)
        # Extract data from setter function
        self._param_setter(func, instance_struct_name, iptab, icode2index)
        
        # Model parameter setter
        ast = self.data["ast"][tag_mset]
        # Find setter function 
        func = func_def(ast, self.cfg["model_param_write_func"])
        if func is None:
            raise Exception("Model parameter write function not found.")
        # Translate cp_getvar
        self._translate_getvar(func, "const", var_rename=True)
        # Extract data from setter function
        self._param_setter(func, model_struct_name, mptab, mcode2index)
        
        # Check parameter types (print warnings)
        self._check_param_types("instance", iptab)
        self._check_param_types("model", mptab)
        
        # Set ignore flag for ignored parameters
        self._ignore_params("instance", iptab, self.cfg["ignore"].get("ipar", []))
        self._ignore_params("model", mptab, self.cfg["ignore"].get("mpar", []))
        
        # Scan for aliases (parameters with no memberName)
        self._process_aliases(mptab, mcode2index, "model")
        self._process_aliases(iptab, icode2index, "instance")

        # Instance parameter getter
        ast = self.data["ast"][tag_ask]
        # Find getter function 
        func = func_def(ast, self.cfg["instance_param_read_func"])
        if func is None:
            raise Exception("Instance parameter read function not found.")
        # Extract instance output variables
        self._param_getter(func, instance_struct_name, iptab, icode2index, True)
        
        # Model parameter getters
        ast = self.data["ast"][tag_mask]
        # Find getter function 
        func = func_def(ast, self.cfg["model_param_read_func"])
        if func is None:
            raise Exception("Model parameter read function not found.")
        # Extract model output variables
        self._param_getter(func, model_struct_name, mptab, mcode2index, False)
        
        # Remove value and given fields of ignored parameters
        # At this point they are not mapped to Verilog-A namespace 
        # so there is noting to remove from there. 
        if self.debug>0:
            print("  Removing structure fields of ignored parameters")
        for p in mptab:
            if p["ignore"]:
                if "memberName" in p:
                    self._c_remove("mod", p["memberName"])
                if "givenFlag" in p:
                    self._c_remove("mod", p["givenFlag"])
            
        for p in iptab:
            if p["ignore"]:
                if "memberName" in p:
                    self._c_remove("inst", p["memberName"])
                if "givenFlag" in p:
                    self._c_remove("inst", p["givenFlag"])
        
        # Remove instance terminal fields from namespace
        # At this point they are not mapped to Verilog-A namespace 
        # so there is noting to remove from there. 
        for f in self.data["terminal_fields"]:
            if self.debug>0:
                print("  Removing instance structure field of terminal", f)
            self._c_remove("inst", f)

        # Remove state field
        # At this point it is not mapped to Verilog-A namespace 
        # so there is noting to remove from there. 
        f = self.data["state_field_name"]
        if f in self.cname["inst"]:
            if self.debug>0:
                print("  Removing instance structure field of state vector index", f)
            self._c_remove("inst", f)
        
        # Remove structure fields for which an ignore is requested
        # At this point they are not mapped to Verilog-A namespace 
        # so there is noting to remove from there. 
        fnames = list(self.cname["mod"].keys())
        for f in fnames:
            if (any([regexp.match(f) is not None for regexp in self.cfg["ignore"].get("mod", [])])):
                if self.debug>0:
                    print("  Removing ignored model struct field", f)
                self._c_remove("mod", f)
        
        fnames = list(self.cname["inst"].keys())
        for f in fnames:
            if (any([regexp.match(f) is not None for regexp in self.cfg["ignore"].get("inst", [])])):
                if self.debug>0:
                    print("  Removing ignored instance struct field", f)
                self._c_remove("inst", f)
        
        # Graft instance and model fields
        # Need to do this again now because some fields might have been removed due to ignored parameters
        # They can be grafted manually so we need to do this now. 
        if "mod" in self.cfg["graft_cname"]:
            self._graft_fields(self.cfg["graft_cname"]["mod"], "mod", warn=False)
        if "inst" in self.cfg["graft_cname"]:
            self._graft_fields(self.cfg["graft_cname"]["inst"], "inst", warn=False)
        
        # Graft parameters
        if "graft_model_params" in self.cfg:
            self._graft_parameter(self.data["mptab"], self.data["mname2index"], self.cfg["graft_model_params"], "model")
        if "graft_instance_params" in self.cfg:
            self._graft_parameter(self.data["iptab"], self.data["iname2index"], self.cfg["graft_instance_params"], "instance")
        
        # Graft aliases
        if "graft_model_param_aliases" in self.cfg:
            self._graft_aliases(self.data["mptab"], self.data["mname2index"], self.cfg["graft_model_param_aliases"], "model")
        if "graft_instance_param_aliases" in self.cfg:
            self._graft_aliases(self.data["iptab"], self.data["iname2index"], self.cfg["graft_instance_param_aliases"], "instance")

        # Get principal parameter
        ppm = self._get_principal_parameter(mptab)
        ppi = self._get_principal_parameter(iptab)
        self.data["pp_model"] = ppm
        self.data["pp_instance"] = ppi
        if ppm is not None:
            if self.debug>0:
                print("  Model principal parameter is", mptab[ppm]["name"])
        if ppi is not None:
            if self.debug>0:
                print("  Instance principal parameter is", iptab[ppi]["name"])
        
        # Add to parameters namespace, skip ignored parameters and aliases
        # Also add given flag to instance/model structure
        for ndx, p in enumerate(mptab):
            if p["ignore"]:
                continue
            if p["isAlias"]:
                continue
            
            # Get C type
            if p["flags"] & self.code2pflag["IF_INTEGER"]:
                tn = "int" 
            elif p["flags"] & self.code2pflag["IF_REAL"]:
                tn = "double"
            elif p["flags"] & self.code2pflag["IF_STRING"]:
                tn = "char*"
            else:
                continue
            
            # Add parameter to C namespace
            self._c_add("mpar", p["name"], {"index": ndx, "type": tn})

            # Add all its aliases to C namespace
            if "aliases" in p:
                for na in p["aliases"]:
                    self._c_add("mpar", na, {"index": ndx, "type": tn})

            if "givenFlag" in p:
                # Add given flag to model structure because it was ignored due to unknown type
                self._c_add("mod", p["givenFlag"], {"index": ndx, "type": "int"})
            elif p["settable"]:
                # Settable parameters must have a given flag
                if self.debug:
                    print("  Warning. Model parameter", p["name"], "has no given flag.")
        for ndx, p in enumerate(iptab):
            if p["ignore"]:
                continue
            if p["isAlias"]:
                continue

            # Get C type
            if p["flags"] & self.code2pflag["IF_INTEGER"]:
                tn = "int" 
            elif p["flags"] & self.code2pflag["IF_REAL"]:
                tn = "double"
            else:
                continue

            # Add parameter to C namespace
            self._c_add("ipar", p["name"], {"index": ndx, "type": tn})

            # Add all its aliases to C namespace
            if "aliases" in p:
                for na in p["aliases"]:
                    self._c_add("ipar", na, {"index": ndx, "type": tn})

            if "givenFlag" in p:
                # Add given flag to instance structure because it was ignored due to unknown type
                self._c_add("inst", p["givenFlag"], {"index": ndx, "type": "int"})
            elif p["settable"]:
                # Settable parameters must have a given flag
                if self.debug:
                    print("  Warning. Instance parameter", p["name"], "has no given flag.")
        
    def _param_access_process_locals(self, what="mod"):
        """
        Process local declarations in parameter getters/setters. 
        """
        if what=="mod":
            tab = self.data["mptab"]
        else:
            tab = self.data["iptab"]

        # Go through instance parameter getters/setters and process local declarations
        # Do not process parameters with vascript entry
        for ndx, p in enumerate(tab):
            if p["ignore"]:
                continue
            if p["isAlias"]:
                continue
            if "vascript" in p:
                continue

            if p["gettable"]:
                # Getter
                ckt_var, obj_var, val_var, script = p["script"]
                cname = what+"ask"
            elif p["settable"]:
                # Setter
                value_var, object_var, script = p["script"]
                cname = what+"set"

            self._process_local_declarations(script, cname)

    def _param_table(self, node, xlat={}):
        """
        Read parameter table from *node*. 
        
        Rename parameters as specified by *xlat* dictionary. 
        """
        tab = []
        for p in node.init.exprs:
            # Extract name
            name = evaluate.eval_expr(p.exprs[0])
            # Translate
            if name in xlat:
                name = xlat[name]
            # Add to table
            tab.append({
                'name': name, 
                'code': evaluate.eval_expr(p.exprs[1]), 
                'flags': evaluate.eval_expr(p.exprs[2]), 
                'descr': evaluate.eval_expr(p.exprs[3]), 
                'settable': False, 
                'gettable': False, 
                'ignore': False 
            })
        
        return tab
    
    def _param_setter(self, func, struct_type, tab, xlat):
        """ 
        Process param setter function *func*. 
        Instance/model structure type name is given by *struct_type*. 
        Parameter table *tab* is updated with collected data. 
        Translator from parameter code to table index is given by *xlat*. 

        Adds the following entries to parameter table entries of 
        writable parameters:
        * memberName .. name of the structure member where the parameter is stored
        * givenFlag  .. name of the structure member holding the parameter given flag
        * script     .. (value_variable_nam, structure_variable_name, AST block)
        * vascript   .. Verilog-A setter, overrides script
        * settable   .. sets it to True because this parameter is settable
        """
        (sw, _, _) = Hierarchy(func.body).first(
            lambda node: isinstance(node, c_ast.Switch)
        )

        # Get names of value and instance/model variables
        value_var = func.decl.type.args.params[1].name
        object_var = func.decl.type.args.params[2].name

        # Get conversion from generic object pointer to object pointer
        object_var = find_cast_decl_var(func.body, struct_type, object_var)

        # Scan all cases
        for case in sw.stmt:
            # Skip default
            if type(case) is c_ast.Default:
                continue
            
            # Get case value
            code = evaluate.eval_expr(case.expr)
            member_name = None
            given_flag = None
            blk = None

            # Unwrap statements from compound blocks
            stmts = case.stmts
            while len(stmts)==1 and isinstance(stmts[0], c_ast.Compound):
                stmts = stmts[0].block_items

            # Is last statement a return/break
            if len(stmts)<1 or type(stmts[-1]) not in [c_ast.Break, c_ast.Return]:
                print(dump_c(case))
                raise Exception(std(case.coord+": No break or return found in case branch"))
            
            # Drop break/return 
            stmts = stmts[:-1]

            # Skip parameters with no statements
            if len(stmts)<1:
                continue

            # Prepare a compound statement
            blk = c_ast.Compound(stmts)

            # Find given flag, collect only the first occurence
            for node, placement, _ in Hierarchy(blk).matches(
                lambda node: isinstance(node, c_ast.Assignment) and 
                isinstance(node.lvalue, c_ast.StructRef) and
                isinstance(node.lvalue.name, c_ast.ID) and
                node.lvalue.name.name == object_var and
                isinstance(node.lvalue.field, c_ast.ID)
                
            ):
                if node.lvalue.field.name.endswith("Given"):
                    # Found given flag
                    if given_flag is None:
                        given_flag = node.lvalue.field.name
                    elif given_flag!=node.lvalue.field:
                        print("  Warning, field", given_flag, "has an alternate candidate", node.lvalue.field.name, "- check manually")
                        print(dump_c(blk, 4))
                else:
                    # Found value member
                    if member_name is None:
                        member_name = node.lvalue.field.name
                    elif member_name!=node.lvalue.field.name:
                        print("  Warning, field", member_name, "has an alternate candidate", node.lvalue.field.name, "- check manually")
                        print(dump_c(blk, 4))

            # Compact script
            transform.compact(blk)
            
            # Store
            ii = xlat[code]
            tab[ii]["memberName"] = member_name
            tab[ii]["givenFlag"] = given_flag
            tab[ii]["script"] = (value_var, object_var, blk) if blk is not None else None
            tab[ii]["settable"] = True
            
    def _check_param_types(self, cls_name, tab):
        """ 
        Check if parameters are of allowed type. 
        *cls_name* is model/instance and is used in teh output messages. 
        *tab* is the parameter table. 

        This function just prints warnings. 
        """
        for p in tab:
            t = p["flags"] 
            
            not_allowed = [ "IF_COMPLEX", "IF_NODE", "IF_INSTANCE", "IF_PARSETREE", "IF_VECTOR", "IF_SELECT", "IF_VSELECT" ]
            for bad_t in not_allowed:
                if p['settable'] and (t & self.code2pflag[bad_t]):
                    print("  Warning:", cls_name, "settable parameter", p["name"], "is", bad_t)

    def _ignore_params(self, cls_name, tab, pats):
        """
        *pats* is a list whose members can be either compiled regexps 
        or pairs of the form (compiled regexp, flag checker function). 

        A flag checker function takes two arguments: parameter descriptor
        and a VADistiller object (for accessing flag constants). 
        
        Marks as ignored all parameters whose name satisfies any of 
        the following
        * matches a compiled regexp in the *pats* list
        * matches a compiled regexp in the *pats* list and the 
        corresponding flag checker function returns True

        A parameter is marked as ignored by setting the ignore field 
        in the parameters table to True. 

        *cls_name* is used in the output message for specifying what 
        kind of parameter is being ignored. 

        *tab* is the parameters table to process. 

        Returns a list of codes corresponding to ignored parameters. 
        """
        ignored_codes = []
        for p in tab:
            if (
                any([
                    (not isinstance(pat, tuple) and (pat.match(p['name']) is not None)) or 
                    (
                        isinstance(pat, tuple) and 
                        (pat[0].match(p['name']) is not None and pat[1](p, self))
                    )
                    for pat in pats
                ])
            ):
                p["ignore"] = True
                if self.debug>0:
                    print("  Ignoring", cls_name, "parameter", p["name"])
                ignored_codes.append(p["code"])
        return set(ignored_codes)

    def _process_aliases(self, tab, c2i, cls_name):
        """
        Scan parameter table *tab* for aliases. 
        An alias is a parameter with IF_REDUNDANT flag set. 

        *c2i* is the code to parameter index translator. 

        *cls_name* is used in the output message to indicate 
        what kind of a parameter this is. 

        Adds an aliases entry to original parameter. 
        The entry lists the names of all aliases. 

        Sets the isAlias entry of the parameter 
        that is an alias to True. 
        """
        last_original = None
        for ii, p in enumerate(tab):
            if not (p["flags"] & self.code2pflag["IF_REDUNDANT"]):
                # This is not an alias
                last_original = ii
                p["isAlias"] = False
            elif "ignore" in p and p["ignore"]:
                # This is an ignored alias
                pass
            else:
                # This is an alias
                if last_original is None:
                    raise Exception("  Alias "+p["name"]+"detected before any original listed")

                p["isAlias"] = True

                if self.debug>0:
                    print("  "+cls_name.capitalize()+" parameter", p["name"], "is an alias for", tab[last_original]["name"])

                if "aliases" not in tab[last_original]:
                    tab[last_original]["aliases"] = []
                tab[last_original]["aliases"].append(p["name"])  

    def _graft_aliases(self, tab, n2i, aliases, cls_name):
        """
        Grafts *aliases* given as a dictionary with alias 
        for key and original name for value. 

        Parameter table is given by *tab*. 
        
        *n2i* is the name to parameter index translator. 

        *cls_name* is used in the output message to indicate 
        what kind of a parameter this is. 
        """
        for aname, oname in aliases.items():
            ndx = n2i[oname]
            p = tab[ndx]
            if "aliases" not in p:
                p["aliases"] = []
            
            if aname in n2i:
                raise Exception("Alias "+aname+" for "+cls_name+" parameter conflicts an existing parameter.")
            
            p["aliases"].append(aname)

    def _param_getter(self, func, struct_type, tab, xlat, isinst=False):
        """
        Processes param getter function *func* and extracts output variables. 
        Instance/model structure type name is given by *struct_type*. 
        *tab* is the parameter table to process. 
        Translator from parameter code to table index is given by *xlat*. 
        If *isinst* is True we are processing instance parameters. Otherwise 
        we are processing model parameters. 

        Adds the following entries to parameter table entries of output variables:
        * gettable .. sets it to True
        * script   .. (circuit_variable_name, structure_variable_name, value_variable_name, AST block)
        * vascript .. Verilog-A getter, overrides script
        """
        (sw, _, _) = Hierarchy(func).first(
            lambda node: isinstance(node, c_ast.Switch)
        )

        # Get names of ckt, instance, and value variables
        ckt_var = func.decl.type.args.params[0].name
        obj_var = func.decl.type.args.params[1].name
        value_var = func.decl.type.args.params[3].name

        # Get conversion from generic object pointer to object pointer
        obj_var = find_cast_decl_var(func.body, struct_type, obj_var)

        # Fold ifs, assume
        # * ckt->CKTcurrentAnalysis is DOING_TRAN
        # * ckt->CKTmode is MODETRAN
        transform.fold_ifs(func, {
                (ckt_var, "CKTcurrentAnalysis"): self.code2pflag["DOING_TRAN"],
                (ckt_var, "CKTmode"): self.code2pflag["MODETRAN"],
            }, None
        )

        # Remove m factor from instance parameter getter. 
        # It is handled by Verilog-A via $mfactor. 
        if isinst:
            self._mfactor_reduction(obj_var, func)
        
        # Go through all cases
        for case in sw.stmt:
            # Skip default
            if type(case) is c_ast.Default:
                continue
            
            # Compute case value (parameter code)
            code = evaluate.eval_expr(case.expr)
            if code not in xlat:
                continue
            
            # Get paramater information
            p = tab[xlat[code]]
            
            # Skip ignored parameters
            if p["ignore"]:
                continue

            # Skip writable parameters (we're hunting for output variables)
            if p["settable"]:
                continue
            
            # Unwrap case statements from compound block
            stmts = case.stmts
            while len(stmts)==1 and isinstance(stmts[0], c_ast.Compound):
                stmts = stmts[0].block_items

            # Is last statement a return/break
            if type(stmts[-1]) not in [c_ast.Break, c_ast.Return]:
                print(dump_c(case))
                raise Exception(std(case.coord+": No break or return found in case branch"))
                
            # Drop break/return 
            stmts = stmts[:-1]

            # Skip parameters with no statements
            if len(stmts)<1:
                continue
            
            # Prepare a compound statement
            blk = c_ast.Compound(stmts)

            # Compact script
            transform.compact(blk)
            
            # Store
            ii = xlat[code]
            tab[ii]["gettable"] = True
            tab[ii]["script"] = (ckt_var, obj_var, value_var, blk)
            print("  Found output variable", p["name"])
    
    def _mfactor_reduction(self, instance_var, ast):
        # Get multiplier value and given field name
        mname = self.cfg["multiplier_parameter"]
        if mname in self.data["iname2index"]:
            ndx = self.data["iname2index"][mname]
            mfield = self.data["iptab"][ndx]["memberName"]
            mgiven = self.data["iptab"][ndx]["givenFlag"]
            # Compile instance_var->mfiled
            mpat = ccex(instance_var+"->"+mfield)
        else:
            # Nothing to do
            return

        # Remove pat*a and a*pat
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "*"
        ):
            if compare_nodes(node.left, mpat):
                placement.replace(node.right)
            elif compare_nodes(node.right, mpat):
                placement.replace(node.left)

        # Remove a*=pat, 
        # No need to replace with lvalue in case this is a part of expression
        # because we eliminated nested assignments
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
            node.op == "*="
        ):
            if compare_nodes(node.rvalue, mpat):
                placement.replace(c_ast.EmptyStatement())

        # Remove a/pat and pat/a
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "/"
        ):
            if compare_nodes(node.right, mpat):
                placement.replace(node.left)
            elif compare_nodes(node.left, mpat):
                node.left = c_ast.Constant("double", "1.0")

        # Fold ifs assuming multiplier given flag is 1
        transform.fold_ifs(ast, { ("instance", mgiven): True }, { instance_var: "instance" })

        # Whatever assignment to m is left, remove it
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and 
            compare_nodes(node.lvalue, mpat)
        ):
            placement.replace(c_ast.EmptyStatement())

        # Whatever reference to m is left, replace it with 1
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: compare_nodes(node, mpat)
        ):
            placement.replace(c_ast.Constant("int", "1"))

    def _graft_parameter(self, tab, n2i, grafts, cls_name):
        """
        Grafts parameters specified in *grafts* list into *tab*. 
        *n2i* is the name to index translator. 
        No code is assigned to the parameter. 
        *cls_name* is used in the output messages to indicate type of 
        the parameter. 

        Grafts is a dictionary of parameters to graft (see graft_model_params 
        and graft_instance_params in config). 
        """
        for gname, gp in grafts.items():
            # Is it an existing parameter
            existing = gname in n2i
            principalflg = 0
            if existing:
                # Get principal parameter flag
                ndx = n2i[gname]
                if tab[ndx]["flags"] & self.code2pflag["IF_PRINCIPAL"]:
                    principalflg = self.code2pflag["IF_PRINCIPAL"]

            # Empty descriptor update
            p={}

            # Graft name
            if not existing:
                p["name"] = gname

            # Is it an output variable
            is_outvar =  gp.get("outvar", False) is False

            # Handle type if given
            if "type" in gp:
                if gp["type"]=="int":
                    flg = self.code2pflag["IF_INTEGER"]
                else:
                    flg = self.code2pflag["IF_REAL"]
                flg |= self.code2pflag["IF_ASK"]
                if is_outvar:
                    flg |= self.code2pflag["IF_SET"]
                    p["settable"] = True
                    p["gettable"] = False
                else:
                    p["settable"] = False
                    p["gettable"] = True
                p["flags"] = flg | principalflg
            
            # Description
            if "descr" in gp:
                p["descr"] = gp["descr"]

            # Not ignored
            p["ignore"] = False

            # Alias
            if existing:
                # For existing parameters, update only if isAlias is given
                if "isAlias" in gp:
                    p["isAlias"] = gp["isAlias"]
            else:
                # For new parameters set isAlias, with False as default
                p["isAlias"] = gp.get("isAlias", False)

            # Value and given flag field name
            if "member_name" in gp:
                p["memberName"] = gp["member_name"]
            
            if "given_flag_name" in gp:
                p["givenFlag"] = gp["given_flag_name"]

            # Default value
            if "default" in gp:
                p["default"] = gp["default"]

            # Getter/setter script
            if "vascript" in gp:
                # Verilog-A
                p["vascript"] = gp["vascript"]
            elif "script" in gp:
                # Compiled C
                if not is_outvar:
                    p["script"] = (gp["value_var"], gp["object_var"], gp["script"])
                else:
                    p["script"] = (gp["ckt_var"], gp["object_var"], gp["value_var"], gp["script"])
                
            # Find parameter 
            if existing:
                # Update existing parameter
                ndx = n2i[gname]
                tab[ndx].update(p)
            else:
                # Add
                ndx = len(tab)
                n2i[gname] = ndx
                # No parameter code (it is a grafted parameter)
                p["code"] = None
                tab.append(p)
                # Add to C namespace, add to VA namespace
                cname = "ipar" if cls_name=="instance" else "mpar"
                # if self._c_add(cname, gname, {"type": gp["type"]}) is None:
                #     raise Exception("Cannot graft "+cls_name+" parameter "+gname+"due to name conflict")
                # self._va_add(cname, gname)

            # Fields need to be grafted manually
            
            if self.debug>0:
                if not existing:
                    print("  Grafted", cls_name, "parameter", gname)
                else:
                    print("  Updated", cls_name, "parameter", gname)

    def _get_principal_parameter(self, tab):
        for ii, p in enumerate(tab):
            t = p["flags"]
            if (
                (t & self.code2pflag["IF_PRINCIPAL"]) and 
                (t & self.code2pflag["IF_SET"] ) and 
                not p["ignore"]
            ):
                return ii

        return None
