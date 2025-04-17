# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import copy
from pycparser import c_ast
from pprint import pprint

from . import astlib, transform, compiler, evaluate
from .astlib import Hierarchy, Placement


class OptParMixin:
    def _is_setter_trivial(self, p, instance=True):
        """
        Returns True if setter of parameter with descriptor *p* 
        is trivial, i.e. of the form (statement order is not important):  
          value_field = va_param_name;
          given_flag_field = 1;

        *instance* is True if this is an instance parameter. 
        
        Returns True for gettable parameters. 
        """
        if p["settable"]:
            # Setters
            value_var, object_var, ast = p["script"]
        elif p["gettable"]:
            # Getters
            return True

        # Setter must be a compound statement with two substatements
        if not isinstance(ast, c_ast.Compound):
            return False

        # No member name
        if "memberName" not in p:
            return True

        # No given flag
        if "givenFlag" not in p:
            return True

        # Get member and given flag VA name
        ns = "inst" if instance else "mod"
        vaname = self.cname[ns][p["memberName"]]["vaname"]
        gf_vaname = self.cname[ns][p["givenFlag"]]["vaname"]
        
        # Find assignment to value field and given flag
        val_ast = None
        flag_ast = None
        for stmt in ast.block_items:
            if (
                isinstance(stmt, c_ast.Assignment) and
                isinstance(stmt.lvalue, c_ast.ID) and 
                stmt.lvalue.name == vaname and
                isinstance(stmt.rvalue, c_ast.ID) and 
                stmt.rvalue.name == p["name"]
            ):
                val_ast = stmt
            
            if (
                isinstance(stmt, c_ast.Assignment) and
                stmt.op == "=" and
                isinstance(stmt.lvalue, c_ast.ID) and 
                stmt.lvalue.name == gf_vaname and
                evaluate.eval_const(stmt.rvalue)==1
            ):
                flag_ast = stmt
        
        return val_ast is not None and flag_ast is not None

    def _count_assignments_in_block(self, ast, simple_defaulting_assignments, given_flags, value_fields, counter_dict):
        """
        Counts assignments to *given_flags* and *value_fields* in *ast*. 

        Ignores *simple_defaulting_assignments*. 
        
        Increases counts in *counter_dict*. 
        """
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
            node.op == "=" and
            isinstance(node.lvalue, c_ast.ID)
        ):
            name = node.lvalue.name
            # Count assignments to given flag
            if (name in given_flags):
                if name not in counter_dict:
                    counter_dict[name] = 1
                else:
                    counter_dict[name] += 1
            
            # Count assignments to value fields that are not simple defaulting assignments
            if (
                name in value_fields and 
                node not in simple_defaulting_assignments
            ):
                if name not in counter_dict:
                    counter_dict[name] = 1
                else:
                    counter_dict[name] += 1
                    
    def _find_defaults(self):
        # Build a translator from translated param_given_field to param index
        # Build a translator from translated param_field to param index
        given2par = {}
        pfield2par = {}
        for ii, p in enumerate(self.data["iptab"]):
            if (
                "givenFlag" in p and p["givenFlag"] is not None and
                "memberName" in p and p["memberName"] is not None and
                not p["ignore"]
            ):
                flg = p["givenFlag"]
                vaname = self.cname["inst"][flg]["vaname"]
                given2par[vaname] = ("ipar", ii)
            
                fld = p["memberName"]
                vaname = self.cname["inst"][fld]["vaname"]
                pfield2par[vaname] = ("ipar", ii)

        for ii, p in enumerate(self.data["mptab"]):
            if (
                "givenFlag" in p and p["givenFlag"] is not None and
                "memberName" in p and p["memberName"] is not None and 
                not p["ignore"]
            ):
                flg = p["givenFlag"]
                vaname = self.cname["mod"][flg]["vaname"]
                given2par[vaname] = ("mpar", ii)
            
                fld = p["memberName"]
                vaname = self.cname["mod"][fld]["vaname"]
                pfield2par[vaname] = ("mpar", ii)
        
        # Look in setup and temp functions for parameter defaulting. 
        # We can have
        # - no defaulting
        # - simple defaulting
        # - advanced defaulting
        # In case of simple defaulting the code is 
        #   if (param_given_field) {
        #     param_field = constant;
        #   }
        # Any other defaulting code is advanced defaulting. 

        # Add defaulting placement and extracted default value to 
        # parameter descriptor. 
        if self.debug>0:
            print("  simplified defaulting candidates")

        # Set of value fields that use simple defaulting
        simple_defaulting_assignments=set()

        asts = [
            astlib.func_def(self.data["ast"]["setup"], self.cfg["setup_func"]), 
            astlib.func_def(self.data["ast"]["temp"], self.cfg["temp_func"])
        ]
        for ast in asts:
            pat = compiler.ccblk("if (!_) _;")
            for node, placement, _ in Hierarchy(ast).matches(
                node=pat, wildcard="_"
            ):
                # Get translated given flag name
                if isinstance(node.cond.expr, c_ast.ID):
                    flag = node.cond.expr.name
                else:
                    flag = None

                # Get first statement if iftrue is a compound with a single statement
                branch = node.iftrue
                if isinstance(branch, c_ast.Compound) and len(branch.block_items)==1:
                    branch = branch.block_items[0]
                
                # Get translated field name and default value
                if (
                    isinstance(branch, c_ast.Assignment) and
                    branch.op == "=" and
                    isinstance(branch.lvalue, c_ast.ID)
                ):
                    member = branch.lvalue.name
                    dfl = evaluate.eval_const(branch.rvalue)
                else:
                    member = None
                    dfl = None
                
                # Do we have a flag, a field, and a default constant value
                if flag is None or member is None or dfl is None:
                    continue
                
                # Look for parameter according to flag name
                pif = given2par.get(flag, -1)

                # Look for parameter according to field name
                pim = pfield2par.get(member, -2)

                # Flag and field agree on same parameter
                if pif is None or pim is None or pif != pim:
                    continue 

                # This is simple defaulting

                # Get parameter descriptor
                ns, ndx = pif
                if ns=="mpar":
                    p = self.data["mptab"][ndx]
                else:
                    p = self.data["iptab"][ndx]
                
                # Was another simple defaulting code found before for this parameter
                if "defaulting" in p:
                    # Yes, mark it None so that we do not use the Verilog-A
                    # defaulting mechanism for this parameter
                    p["defaulting"] = None
                    
                    # Not a candidate for simple defaulting anymore, remove default value
                    del p["default"]
                    
                    # Remove from simple defaulting assignments list
                    if branch in simple_defaulting_assignments:
                        simple_defaulting_assignments.remove(branch)

                    if self.debug:
                        print("  Conflicting default code for", p["name"])
                    continue

                # Store defaulting placement
                p["defaulting"] = placement

                # Store default value as string
                if isinstance(dfl, str):
                    p["default"] = "\""+dfl+"\""
                else:
                    p["default"] = str(dfl)

                # Add to list of simple defaulting assignments
                simple_defaulting_assignments.add(branch)
                
                if self.debug:
                    print("    ", ns, p["name"], "default=", dfl)
        
        if self.debug>0:
            print("  simple defaulting assignments")
            for ast in simple_defaulting_assignments:
                print("    "+compiler.dump_c(ast))
        
        # Prepare assignment counters dictionary
        assignment_counts = {}

        # Go through all setters and getters of model parameters
        for p in self.data["mptab"]:
            if p["ignore"] or p["isAlias"] or "memberName" not in p or "vascript" in p:
                continue

            if p["settable"]:
                # Settable parameter
                value_var, object_var, ast = p["script"]
                # Is this a trivial setter? 
                if self._is_setter_trivial(p, instance=False):
                    # Skip counting in trivial setters
                    if self.debug:
                        print("  setter is trivial for mpar", p["name"])
                    continue
            elif p["gettable"]:
                # Gettable parameter
                ckt_var, obj_var, val_var, ast = p["script"]
            else:
                continue

            # Count assignments
            self._count_assignments_in_block(ast, simple_defaulting_assignments, given2par, pfield2par, assignment_counts)

        # Go through all setters and getters of instance parameters
        for p in self.data["iptab"]:
            if p["ignore"] or p["isAlias"] or "memberName" not in p or "vascript" in p:
                continue

            if p["settable"]:
                # Settable parameter
                value_var, object_var, ast = p["script"]
                # Is this a trivial setter? 
                if self._is_setter_trivial(p, instance=True):
                    # Skip counting in trivial setters
                    if self.debug:
                        print("  setter is trivial for ipar", p["name"])
                    continue
            elif p["gettable"]:
                # Gettable parameter
                ckt_var, obj_var, val_var, ast = p["script"]
            else:
                continue

            # Count assignments
            self._count_assignments_in_block(ast, simple_defaulting_assignments, given2par, pfield2par, assignment_counts)
        
        # Go through code, count assignments
        for tag, func_name in self.cfg["code_segments"]:
            ast = self.data["ast"].get(tag, None)
            if ast is None:
                continue
            func = astlib.func_def(ast, func_name)
            if func is None:
                continue

            self._count_assignments_in_block(ast, simple_defaulting_assignments, given2par, pfield2par, assignment_counts)

        if self.debug>0:
            print("  assignment counts")
            for vaname, cnt in assignment_counts.items():
                print("    "+vaname, ":", cnt)
        
        # Find parameter fields that will be replaced with va_param_name. 
        # Such fields must have no assignments. 
        # Remove the defaulting code for these parameters.  
        # Remove structure field from namespace. 
        # Prevent dumping of field assignment code. 
        pfield_xlat = {}
        for vaname, (ns, ndx) in pfield2par.items():
            if ns=="mpar":
                p = self.data["mptab"][ndx]
            else:
                p = self.data["iptab"][ndx]

            if p["ignore"] or not p["settable"] or p["isAlias"] or "memberName" not in p:
                continue

            if assignment_counts.get(vaname, 0)>0:
                continue

            # if "defaulting" not in p or p["defaulting"] is None:
            #     continue

            # Remove defaulting code
            if "defaulting" in p and p["defaulting"] is not None:
                p["defaulting"].replace(c_ast.EmptyStatement())

            # Store removed field key
            removed_key = self.vanames[vaname]

            # Remove structure field from namespace
            self._va_remove(vaname)

            # Remove setter (prevents generation of field assignment code)
            p["script"] = None

            # Add to translator of eliminated cname entries
            self.cname_replacements[removed_key] = (ns, p["name"])

            # Create translator
            pfield_xlat[vaname] = p["name"]

        if self.debug:
            print("  Eliminated structure members")
            for key, replacement in self.cname_replacements.items():
                print("    ", key, "->", replacement)
        
        # Find given flag fields that will be replaced with $param_given(name). 
        # Such given flags must never be assigned to. 
        # Remove given flag field for parameter descriptor. 
        # Remove structure field from namespace. 
        given_xlat = {}
        for vaname, (ns, ndx) in given2par.items():
            if ns=="mpar":
                p = self.data["mptab"][ndx]
            else:
                p = self.data["iptab"][ndx]
            
            if p["ignore"] or not p["settable"] or p["isAlias"] or "givenFlag" not in p:
                continue
            
            if assignment_counts.get(vaname, 0)>0:
                continue

            # Remove givenFlag from p
            del p["givenFlag"]

            # Remember key
            key = self.vanames[vaname]

            # Remove from C and VA namespace
            self._va_remove(vaname)

            self.cname_replacements_flags[key] = (ns, p["name"])

            # Add to translator vaname -> param name
            given_xlat[vaname] = p["name"]
        
        if self.debug:
            print("  Eliminated given flags")
            for key, replacement in self.cname_replacements_flags.items():
                print("    ", key, "->", "$param_given", replacement)
        
        # Do the translation in setters/getters, simplify code
        for kind in [ "mptab", "iptab" ]:
            for p in self.data[kind]:
                if p["ignore"] or p["isAlias"] or "script" not in p or p["script"] is None or "vascript" in p:
                    continue 
                
                if p["settable"]:
                    # Setter
                    value_var, object_var, script = p["script"]
                elif p["gettable"]:
                    # Getter
                    ckt_var, obj_var, val_var, script = p["script"]
                
                # Remove assignments to param given fields
                for node, placement, _ in Hierarchy(script).matches(
                    lambda node: isinstance(node, c_ast.Assignment) and 
                    node.op == "=" and 
                    isinstance(node.lvalue, c_ast.ID)
                ):
                    if node.lvalue.name in given_xlat:
                        placement.replace(c_ast.EmptyStatement())

                # Translate param given and value fields
                for node, placement, _ in Hierarchy(script).matches(
                    lambda node: isinstance(node, c_ast.ID)
                ):
                    if node.name in given_xlat:
                        pn = given_xlat[node.name]
                        placement.replace(c_ast.ID("$param_given("+pn+")"))
                    
                    if node.name in pfield_xlat:
                        pn = pfield_xlat[node.name]
                        placement.replace(c_ast.ID(pn))

                transform.compact(script)
        
        # Do the translation in code, simplify code
        for tag, func_name in self.cfg["code_segments"]:
            ast = self.data["ast"].get(tag, None)
            if ast is None:
                continue
            func = astlib.func_def(ast, func_name)
            if func is None:
                continue
            for node, placement, _ in Hierarchy(func).matches(
                lambda node: isinstance(node, c_ast.ID)
            ):
                if node.name in given_xlat:
                    pn = given_xlat[node.name]
                    placement.replace(c_ast.ID("$param_given("+pn+")"))
                
                if node.name in pfield_xlat:
                    pn = pfield_xlat[node.name]
                    placement.replace(c_ast.ID(pn))

            transform.compact(ast)
