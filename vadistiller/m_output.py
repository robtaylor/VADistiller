# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast

import datetime, os, subprocess, sys 
from pprint import pprint 

from . import astlib, transform
from .compiler import dump_c
from .c2va import VADump

class VAOutputMixin:
    # Mapping from C to Verilog-A type
    vaTypeMap = {
        "double": "real", 
        "int": "integer", 
        "char*": "string", 
    }

    def _dump_function(self, ind, func_desc, dumper):
        """
        Dump an analog function with description *func_desc*. 
        A description is a pair holding
        * the function C AST
        * list of (name, type) pairs of local variable declarations

        *ind* is the indentation. *dumper* is the code dumper. 
        """
        funcdef, decls = func_desc

        txt = ""
        fcty = funcdef.decl.type.type.type.names[0]
        if fcty != "void":
            txt += (" "*ind)+"analog function "+self.vaTypeMap[fcty]+" "+funcdef.decl.type.type.declname+";\n"
        else:
            txt += (" "*ind)+"analog function real "+funcdef.decl.type.type.declname+";\n"

        ind += 2

        # Collect argument names, types, and whether they are in or inout
        arg_proc = []
        for arg in funcdef.decl.type.args:
            name = arg.name
            if isinstance(arg.type, c_ast.TypeDecl):
                t = arg.type.type.names[0]
                inout = False
            else:
                t = arg.type.type.type.names[0]
                inout = True
            arg_proc.append((name, t, inout))

        # Dump in/inout for each agrument, order is important
        first = True
        first_inout = None
        for name, _, inout in arg_proc:
            if inout is not first_inout:
                if first_inout is not None:
                    txt += ";\n"
                if inout:
                    txt += (" "*ind)+"inout "
                else:
                    txt += (" "*ind)+"input "
                first_inout = inout
                first = True
            if not first:
                txt += ", "
            else:
                first = False
            txt += name
        if len(arg_proc)>0:
            txt += ";\n"

        # Argument types
        for name, ty, _ in arg_proc:
            txt += (" "*ind)+self.vaTypeMap[ty]+" "+name+";\n"
        
        # Local variables declaration
        for name, cty in decls:
            txt += (" "*ind)+self.vaTypeMap[cty]+" "+name+";\n"

        txt += (" "*ind)+"begin\n"
        ind += 2

        # For a void function return a dummy 0 so vampyre won't complain
        if fcty == "void":
            txt += (" "*ind)+funcdef.decl.type.type.declname+" = 0;\n"

        dumper.set_indent(ind)
        dumper.func_name = funcdef.decl.type.type.declname
        txt += dumper(funcdef.body)+"\n"
        
        ind -= 2
        txt += (" "*ind)+"end\n"

        ind -= 2
        txt += (" "*ind)+"endfunction\n"

        return txt

    def _dump_param(self, ind, p, cdat, isinst=False):
        """
        Dumps parameter with table entry *p* and C namespace entry *cdat*. 
        *isinst* must be set to True for instance parameters. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        if p["ignore"]:
            return txt
        if not p["settable"]:
            return txt
        if p["isAlias"]:
            return txt
        
        pname = cdat["vaname"]
        t = self.vaTypeMap[cdat["type"]]
        txt += (" "*ind) + '(* desc = "'+p["descr"] + '"'
        if isinst:
            txt += ', type = "instance"'
        txt += ' *) parameter '+t+' '+pname+" = "
        txt += p["default"] if "default" in p else "0"
        txt += ";\n"

        if "aliases" in p:
            for a in p["aliases"]:
                txt += (" "*ind) + "aliasparam "+a+" = "+pname+";\n"
        
        return txt

    def _dump_outvar(self, ind, p, cdat):
        """
        Dumps output variable with table entry *p* and C namespace entry *cdat*. 
        
        *ind* is the number of indent spaces. 
        """
        txt = ""
        if p["ignore"]:
            return txt
        if not p["gettable"]:
            return txt
        if p["isAlias"]:
            return txt
        
        # Get name and type
        pname = cdat["vaname"]
        t = self.vaTypeMap[cdat["type"]]

        # Dump
        txt += (" "*ind) + '(* desc = "'+p["descr"] + '"'
        txt += ' *) '+t+' '+pname+";\n"

        return txt
    
    def _dump_fields(self, ind, category):
        """
        Dump structure fields from C namespace *category*. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        if category not in self.cname:
            return txt

        init_type_set = set(["integer", "real"])

        for cname, cn in self.cname[category].items():
            t = self.vaTypeMap[cn["type"]]
            name = cn["vaname"]
            
            if True or "Given" in name:
                # Initialize given flags
                txt += (" "*ind) + t + " " + name + " = 0;\n"
            elif self.cfg["initialize_variables"] and t in init_type_set:
                # Initialize every integer/real (if the user wants it initialized)
                txt += (" "*ind) + t + " " + name + " = 0;\n"
            else:
                # No initialization
                txt += (" "*ind) + t + " " + name + ";\n"

        return txt

    def _dump_locals(self, ind, category):
        """
        Dump local variables. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        if category not in self.cname:
            return txt
        
        init_type_set = set(["integer", "real"])

        for cname, cn in self.cname[category].items():
            t = self.vaTypeMap[cn["type"]]
            name = cn["vaname"]
            dim = cn.get("dim", None)
            
            # Initialize locals if init is given in c namespace
            if dim is None:
                # Scalar
                if "init" in cn:
                    # Scalar with given initialization
                    txt += (" "*ind) + t + " " + name + " = " + cn["init"]
                elif self.cfg["initialize_variables"] and t in init_type_set:
                    # Initialize every integer/real (if the user wants it initialized)
                    txt += (" "*ind) + t + " " + name + " = 0"
                else:
                    # No initialization
                    txt += (" "*ind) + t + " " + name
                txt += ";\n"
            else:
                # Array
                for ii in range(dim):
                    if "init" in cn:
                        # Initialization given
                        txt += (" "*ind) + t + " " + name + "_" + str(ii) + " = " + cn["init"][ii]
                    elif self.cfg["initialize_variables"] and t in init_type_set:
                        # Initialize every integer/real (if the user wants it initialized)
                        txt += (" "*ind) + t + " " + name + "_" + str(ii) + " = 0"
                    else:
                        # No initialization
                        txt += (" "*ind) + t + " " + name + "_" + str(ii)
                    txt += ";\n"
        
        return txt

    def _translate_setter(self, p, xlat, isinst=False):
        """
        Translate parameter setter for parameter with table entry *p*. 
        Use translator table *xlat*. If this is an instance parameter 
        *isinst* must be set to True. 

        Does not translate if parameter has a vascript entry. 
        """
        if "vascript" in p:
            return

        # Get value variable, object variable, and script
        value_var, object_var, script = p["script"]

        # Get parameter name and structure member name
        pname = p["name"]
        member = p["memberName"]

        # Get the Verilog-A name of the structure field
        nsname = self.cname["inst" if isinst else "mod"][member]["vaname"]
        
        # Handle message output
        self._process_messages(script)

        # Prepare translator
        fieldxlat = {}
        fieldxlat.update(xlat)

        # Set up structure variable translation and
        # value translation (handles only real and integer SPICE3 values)
        objt = "instance" if isinst else "model"
        fieldxlat.update({
            ("value", "rValue"): pname, 
            ("value", "iValue"): pname, 
            ("value", "sValue"): pname, 
            (objt, member): nsname, 
        })
        varxlat = {
            value_var: "value", 
            object_var: objt
        }

        # Translate struct references
        transform.StructRefTranslator(varxlat, fieldxlat)(script)

        # Get rid of m parameter
        if isinst:
            self._mfactor_reduction(object_var, script)
        
        if self.debug>1:
            print("    ", pname, "assignment, AST after translation")
            print(dump_c(script, 6))

    def _assign_param(self, ind, p, dumper, isinst=False):
        """
        Dump parameter assignment to structure field. 
        
        Assignment code is taken from parameter table entry *p*. 
        
        If this is an instance parameter *isinst* must be set to True. 
        
        *dumper* is the code dumper object. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        
        pname = p["name"]
        
        if "vascript" in p:
            # If a vascript member is available it is a Verilog-A script that 
            # does the parameter assignment. This script is specified for 
            # grafted parameters. 
            txt = transform.indent_text(ind, self._translate_to_ns(p["vascript"]))+"\n"
        elif p["script"] is not None:
            # Otherwise, if script member is not None the value variable 
            # and the object variable are obtained
            value_var, object_var, script = p["script"]
            
            # Wrap in if
            out = c_ast.If(c_ast.ID("$param_given("+pname+")"), 
                script, None
            )

            # Cleanup
            self._remove_labels(script)
            self._cleanup_statements(script)

            txt += dumper(out) + "\n"
        
        return txt

    def _translate_getter(self, p, xlat, isinst=False):
        """
        Translate parameter setter for parameter with table entry *p*. 
        Use translator table *xlat*. If this is an instance parameter 
        *isinst* must be set to True. 

        Does not translate if parameter has a vascript entry. 
        """
        if "vascript" in p:
            return

        pname = p["name"]
        
        # Get circuit variable, object variable, value variable, and script
        ckt_var, obj_var, val_var, script = p["script"]

        # Handle message output
        self._process_messages(script)

        # Prepare translator
        fieldxlat = {}
        fieldxlat.update(xlat)
        
        # Set up structure variable translation and
        # value translation (handles only real and integer SPICE3 values)
        fieldxlat.update({
            ("value", "rValue"): pname, 
            ("value", "iValue"): pname, 
            ("value", "sValue"): pname
        })
        varxlat = {
            val_var: "value", 
            ckt_var: "circuit", 
            obj_var: "instance" if isinst else "model", 
        }
        if isinst and self.cfg.get("outvar_model_var", None) is not None:
            varxlat["model"] = self.cfg["outvar_model_var"]

        ast = script
        if self.debug>1:          
            print("    ", pname, "getter AST before translation")
            print(dump_c(ast, 6))

        # Translate ckt members, use new value in each load call
        self._translate_ckt_simparam(ast, ckt_var, "lconst")
        
        # Translate struct references
        transform.StructRefTranslator(varxlat, fieldxlat)(ast)

        # Translate states (instance output variables)
        if isinst:
            self._translate_states(ast, ckt_var, obj_var)

        # Translate inputs (instance output variables)
        if isinst:
            self._translate_inputs(ast, ckt_var, obj_var)
        
        if self.debug>1:
            print("    ", pname, "getter AST after translation")
            print(dump_c(ast, 6))

    def _assign_outvar(self, ind, p, dumper, isinst=False):
        """
        Dump output variable assignment. 
        
        Assignment code is taken from parameter table entry *p*.
        
        If this is an instance parameter *isinst* must be set to True. 

        *dumper* is the code dumper object. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        
        # Get parameter name
        pname = p["name"]

        if "vascript" in p:
            # If a vascript member is available it is a Verilog-A script that 
            # does the parameter assignment. This script is specified for 
            # grafted parameters. 
            txt = transform.indent_text(ind, self._translate_to_ns(p["vascript"]))+"\n"
        elif p["script"] is not None:
            # Otherwise, if script member is not None the circuit variable, 
            # the object variable, and the value variable are obtained
            ckt_var, obj_var, val_var, script = p["script"]

            # Cleanup
            self._remove_labels(script)
            self._cleanup_statements(script)

            txt = dumper(script) + "\n"

        return txt


    def va_output(self):
        # Variable translator for parameter assignments to structure fields
        xlat = self._variable_translator()

        # Translate instance setters
        if self.debug>0:
            print("  Translating instance setters")
        
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["iname2index"]:
                continue
            ndx = self.data["iname2index"][pname]
            p = self.data["iptab"][ndx]
            if p["ignore"] or not p["settable"] or p["isAlias"] or "memberName" not in p:
                continue
            if self.debug>0:
                print("    ", pname)
            self._translate_setter(p, xlat, True)

        # Translate model setters
        if self.debug>0:
            print("  Translating model setters")

        for name, entry in self.cname["mpar"].items():
            pname = entry["vaname"]
            if pname not in self.data["mname2index"]:
                continue
            ndx = self.data["mname2index"][pname]
            p = self.data["mptab"][ndx]
            if p["ignore"] or not p["settable"] or p["isAlias"] or "memberName" not in p:
                continue
            if self.debug>0:
                print("    ", pname)
            self._translate_setter(p, xlat, False)
            
        # Translate Instace getters
        if self.debug>0:
            print("  Translating instance getters")
        
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["iname2index"]:
                continue
            ndx = self.data["iname2index"][pname]
            p = self.data["iptab"][ndx]
            if not p["gettable"] or p["ignore"] or p["isAlias"]:
                continue
            if self.debug>0:
                print("    ", pname)
            self._translate_getter(p, xlat, True)

        # Translate model getters
        if self.debug>0:
            print("  Translating model getters")
        
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["mname2index"]:
                continue
            ndx = self.data["mname2index"][pname]
            p = self.data["mptab"][ndx]
            if not p["gettable"] or p["ignore"] or p["isAlias"]:
                continue
            if self.debug>0:
                print("    ", pname)
            self._translate_getter(p, xlat, False)

        # Optimize code
        self._find_defaults()
        
        # Get timestamp
        tstamp = datetime.datetime.now(datetime.timezone.utc)

        # Get source version
        if "version" not in self.cfg:
            d = os.getcwd()
            os.chdir(self.cfg["sources"])
            version = subprocess.check_output(['git', 'describe', '--tags']).decode('utf-8').strip()
            os.chdir(d)
        else:
            version = self.cfg["version"]

        # Initial indent
        ind = 0
        txt = ""

        # Code dumper
        dumper = VADump(self, ind)

        if self.debug>0:
            print("Verilog-A model output")

        if self.debug>0:
            print("  header")

        txt += "// Model generated by Verilog-A Distiller.\n"
        txt += "// (c)"+tstamp.strftime('%Y')+" Arpad Buermen. All rights reserved.\n"
        txt += "// SPDX-License-Identifier: AGPL-3.0-or-later\n"
        txt += "// \n"
        txt += "// SPICE flavour: "+self.cfg["style"]+"\n"
        txt += "// Version      : "+version+"\n"
        txt += "// Origin       : "+self.cfg["version_origin"]+"\n"
        txt += "// Date         : "+tstamp.strftime('%Y-%m-%d %H:%M:%S')+" UTC\n"
        txt += "// Module name  : "+self.cfg["va_module"]+"\n"
        txt += "// Model variant: "+self.cfg["model_variant"]+"\n"
        txt += "// \n"

        if "comments" in self.cfg:
            txt += "// Notes:\n"
            txt += "//   Parameter m was replaced with builtin Verilog-A parameter $mfactor.\n" 
            txt += "//\n"
            txt += "//   All parameters and output variables refer to a single parallel instance,\n" 
            txt += "//   even if $mfactor>1.\n" 
            
            split_comments = self.cfg["comments"].strip().split("\n")
            if len(split_comments)>0:
                txt += "//\n"
            for l in split_comments:
                txt += "//   "+l+"\n"

            txt += "//\n"

            if (
                "outvars_intnodes" not in self.cfg.get("irrelevant_variant_flags", set()) and
                self.cfg["outvars_intnodes"]
            ):
                txt += "//   This model exposes output variables that can lead to creation of\n"
                txt += "//   implicit equations by OpenVAF.\n"
                txt += "//\n"

            if "noise" in [tag for tag, _ in self.cfg["code_segments"]]:
                flg_relevant = "simplified_noise" not in self.cfg.get("irrelevant_variant_flags", set())
                if (
                    flg_relevant and
                    self.cfg["simplified_noise"]
                ):
                    txt += "//   Simplified noise model used (ignores capacitive current).\n"
                    txt += "//   Appropriate only for small-signal noise analysis.\n"
                else:
                    txt += "//   Full noise model used (appropriate for all noise analyses).\n"
                    if flg_relevant:
                        txt += "//   OpenVAF may create implicit equations.\n"
                txt += "//\n"
                
        
        if len(self.data["cp_vars"]) > 0:
            w = max([len(k) for k, _ in self.data["cp_vars"]])
            txt += "// SPICE variable mapping\n"
            # Unique names with namespace of encounter
            # for k, cname in {k: cname for k, cname in self.data["cp_vars"]}.items():
            name_dict = {k: cname for k, cname in self.data["cp_vars"]}
            for k in sorted(name_dict.keys()):
                cname = name_dict[k]
            
                # k is the cp variable name, get constant name
                const_name, xl = self.cfg["cp_var_translate"][k]
                if xl is None:
                    # Look in constants
                    xl =self.cname[cname][const_name]["verbatim"]
                txt += "//   %*s -> %s\n" % (w, k, xl)            
            txt += "//\n"

        if len(self.data["ckt_members"])>0:
            # Determine maximal length
            w = max([len(k) for (k, _) in self.data["ckt_members"]])
            txt += "// CKTcircuit member mapping\n"
            # Make list of unique ckt members
            for k in sorted(list(set([k for (k, _) in self.data["ckt_members"]]))):
                txt += "//   %*s -> %s\n" % (w, k, self.cfg["ckt_member_translate"][k])
            
            txt += "//\n"

        txt += "// Source files and copyright information:\n"
        next_tags = self.data["sources_order"][1:] + [ None ]
        for tag, next_tag in zip(self.data["sources_order"], next_tags):
            fname = self.data["sources"][tag]
            txt += "//   " + fname + "\n"
            cred = self.data["credits"].get(tag, "")
            cred_nxt = self.data["credits"].get(next_tag, "")
            if cred!=cred_nxt or next_tag is None:
                for c in self.data["credits"][tag]:
                    txt += "//     " + c + "\n"

        txt += "\n"

        if self.debug>0:
            print("  includes")

        txt += (" "*ind) + """`include "constants.vams"\n"""
        txt += (" "*ind) + """`include "disciplines.vams"\n"""
        txt += "\n"

        if self.debug>0:
            print("  module header")

        txt += (" "*ind) + "module "+self.cfg["va_module"]+"("
        txt += ", ".join(self.cfg["terminals"])
        txt += ");\n"

        ind += 2
        
        # Terminals and internal nodes
        txt += (" "*ind) + "inout " + (", ".join(self.cfg["terminals"])) + ";\n"
        internals = [ v for k, v in self.cfg["internals_xlat"].items() ]
        txt += (" "*ind) + "electrical " + (", ".join(self.cfg["terminals"]+internals)) + ";\n"

        # Branches
        for _, [br, np, nn] in self.data["flow_node_fields"].items():
            np = self.data["node_field_to_va"][np]
            if nn is not None:
                nn = self.data["node_field_to_va"][nn]
            txt += (" "*ind) + "branch "
            if nn is None:
                txt += "("+np+") "
            else:
                txt += "("+np+", "+nn+") "
            txt += br+";\n"

        if ("module", None) in self.cfg["va_code"]:
            txt += transform.indent_text(ind, self._translate_to_ns(self.cfg["va_code"][("module", None)]))+"\n"

        # Instance parameters
        if self.debug>0:
            print("  instance parameters")

        txt += "\n"
        txt += (" "*ind) + "// Instance parameters\n"
        # Dump principal parameter first
        pndx = self.data["pp_instance"]
        if pndx is not None:
            # Get parameter data and name
            p = self.data["iptab"][pndx]
            pname = p["name"]
            # Get C namespace information .
            cdat = self.cname["ipar"][pname]
            # Dump
            txt += self._dump_param(ind, p, cdat, True)
        # Then dump the rest
        for pname in self.cname["ipar"]:
            # Not in name to index translator, skip
            if pname not in self.data["iname2index"]:
                continue
            ndx = self.data["iname2index"][pname]
            # Skip principal parameter
            if ndx == pndx:
                continue
            # Get C namespace information and parameter data
            cdat = self.cname["ipar"][pname]
            p = self.data["iptab"][ndx]
            # Dump
            txt += self._dump_param(ind, p, cdat, True)

        # Model parameters
        if self.debug>0:
            print("  model parameters")
        
        txt += "\n"
        txt += (" "*ind) + "// Model parameters\n"
        # Dump principal parameter first
        pndx = self.data["pp_model"]
        if pndx is not None:
            # Get parameter data and name
            p = self.data["mptab"][pndx]
            pname = p["name"]
            # Get C namespace information .
            cdat = self.cname["mpar"][pname]
            # Dump
            txt += self._dump_param(ind, p, cdat, False)
        # Then dump the rest
        for pname in self.cname["mpar"]:
            # Not in name to index translator, skip
            if pname not in self.data["mname2index"]:
                continue
            ndx = self.data["mname2index"][pname]
            # Skip principal parameter
            if ndx == pndx:
                continue
            # Get C namespace information and parameter data
            cdat = self.cname["mpar"][pname]
            p = self.data["mptab"][ndx]
            # Dump
            txt += self._dump_param(ind, p, cdat, False)

        # Instance output variables
        if self.debug>0:
            print("  instance output variables")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance output variables\n"
        for pname in self.cname["ipar"]:
            # Not in name to index translator, skip
            if pname not in self.data["iname2index"]:
                continue
            # Get index
            ndx = self.data["iname2index"][pname]
            # Get C namespace information and parameter data
            cdat = self.cname["ipar"][pname]
            p = self.data["iptab"][ndx]
            # Dump
            txt += self._dump_outvar(ind, p, cdat)

        # Model output variables
        if self.debug>0:
            print("  model output variables")
        
        txt += "\n"
        txt += (" "*ind) + "// Model output variables\n"
        for pname in self.cname["mpar"]:
            # Not in name to index translator, skip
            if pname not in self.data["mname2index"]:
                continue
            # Get index
            ndx = self.data["mname2index"][pname]
            # Get C namespace information and parameter data
            cdat = self.cname["mpar"][pname]
            p = self.data["mptab"][ndx]
            # Dump
            txt += self._dump_outvar(ind, p, cdat)

        if self.debug>0:
            print("  structure fields")
        
        # Instance structure fields
        txt += "\n"
        txt += (" "*ind) + "// Instance fields\n"
        txt += self._dump_fields(ind, "inst")
        
        # Model structure fields
        txt += "\n"
        txt += (" "*ind) + "// Model fields\n"
        txt += self._dump_fields(ind, "mod")

        # Extra structure fields
        for cname, info in self.cfg["structures"].items():
            if cname in [ "inst", "mod" ]:
                continue
            name, _, _, _ = info
            txt += "\n"
            txt += (" "*ind) + "// Structure: "+name+"\n"
            txt += self._dump_fields(ind, cname)
                
        # States
        txt += "\n"
        txt += (" "*ind) + "// States\n"
        txt += self._dump_fields(ind, "state")

        # Local variables
        if self.debug>0:
            print("  local variables")

        txt += "\n"
        txt += (" "*ind) + "// Model parameter access locals\n"
        txt += self._dump_locals(ind, "modask")
        txt += self._dump_locals(ind, "modset")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance parameter access locals\n"
        txt += self._dump_locals(ind, "instask")
        txt += self._dump_locals(ind, "instset")

        txt += "\n"
        txt += (" "*ind) + "// Device setup locals\n"
        txt += self._dump_locals(ind, "setup")
        
        txt += "\n"
        txt += (" "*ind) + "// Device temperature dependence locals\n"
        txt += self._dump_locals(ind, "temp")
        
        txt += "\n"
        txt += (" "*ind) + "// Device load locals\n"
        txt += self._dump_locals(ind, "load")

        txt += "\n"
        txt += (" "*ind) + "// Device noise locals\n"
        txt += self._dump_locals(ind, "noise")

        # Constants
        if self.debug>0:
            print("  Global constants")

        # Constants in data["constants_code"]
        txt += "\n"
        txt += (" "*ind) + "// Global constants\n"
        ast = self.data["constants_code"]
        dumper.set_indent(ind)
        txt += dumper(ast) + "\n"

        # Encountered ckt members that map to global constants
        for member, cname in sorted(list(self.data["ckt_members"])):
            # Only global constants
            if cname!="const":
                continue
            const_name, _ = self.cfg["ckt_member_translate"][member][:2]
            # Inline replacement, no constant
            if const_name is None:
                continue
            desc = self.cname[cname][const_name]
            # No verbatim definition, must be dumped from constants_code
            if desc["verbatim"] is None:
                continue
            txt += (" "*ind) + self.vaTypeMap[desc["type"]]+" "+desc["vaname"]+" = "+desc["verbatim"]+";\n"
            
        # Encountered cp variables that map to global constants
        for varname, cname in sorted(list(self.data["cp_vars"])):
            const_name, xl = self.cfg["cp_var_translate"][varname]
            # Do we have aa translation for inlining
            if xl is None:
                # No, look in constants and add a constant
                desc = self.cname[cname][const_name]
                txt += (" "*ind) + self.vaTypeMap[desc["type"]]+" "+desc["vaname"]+" = "+desc["verbatim"]+";\n"

        # Encountered ckt members that map to load constants
        # Just declare, set later
        txt += "\n"
        txt += (" "*ind) + "// Evaluation constants\n"
        for member, cname in sorted(list(self.data["ckt_members"])):
            # Only load constants
            if cname!="lconst":
                continue
            const_name, _ = self.cfg["ckt_member_translate"][member]
            # Inline replacement, no constant
            if const_name is None:
                continue
            desc = self.cname[cname][const_name]
            # No verbatim definition, must be dumped from constants_code
            if desc["verbatim"] is None:
                continue
            txt += (" "*ind) + self.vaTypeMap[desc["type"]]+" "+desc["vaname"]+" = 0;\n"
            
        # Analog functions
        txt += "\n"
        txt += (" "*ind) + "// Translated function definitions\n"
        first = True
        for func in self.data["func_defs"]:
            if not first:
                txt += "\n"
            else:
                first =False
            txt += self._dump_function(ind, func, dumper)

        # Verbatim analog functions
        # Analog functions
        if "verbatim_va_functions" in self.cfg and len(self.cfg["verbatim_va_functions"])>0:   
            txt += "\n"
            txt += (" "*ind) + "// Verbatim analog functions\n"
            first = True
            for f in self.cfg["verbatim_va_functions"]:
                if first:
                    first = False
                else:
                    txt += "\n\n"
                txt += transform.indent_text(ind, f)
            txt += "\n"

        # Analog block
        if self.debug>0:
            print("  analog block header")
        
        txt += "\n"
        txt += (" "*ind) + "// Analog block\n"
        txt += (" "*ind) + "analog begin\n"
        ind += 2
        dumper.set_indent(ind)
        
        # No ckt members to $simparam translation for parameter to field assignments
        # because ckt pointer is not given to DEVparam(), DEVmParam()

        # Assign parameters to instance fields
        if self.debug>0:
            print("  instance field assignments")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance field assignments\n"
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["iname2index"]:
                continue
            ndx = self.data["iname2index"][pname]
            p = self.data["iptab"][ndx]
            if p["ignore"] or not p["settable"] or p["isAlias"] or "memberName" not in p:
                continue
            if self.debug>0:
                print("    ", pname)
            txt += self._assign_param(ind, p, dumper, True)

        # Assign parameters to model fields
        if self.debug>0:
            print("  model field assignments")

        txt += "\n"
        txt += (" "*ind) + "// Model field assignments\n"
        for name, entry in self.cname["mpar"].items():
            pname = entry["vaname"]
            if pname not in self.data["mname2index"]:
                continue
            ndx = self.data["mname2index"][pname]
            p = self.data["mptab"][ndx]
            if p["ignore"] or not p["settable"] or p["isAlias"] or "memberName" not in p:
                continue
            if self.debug>0:
                print("    ", pname)
            txt += self._assign_param(ind, p, dumper, False)

        # Assign evaluation constants
        txt += "\n"
        txt += (" "*ind) + "// Evaluation constants\n"
        for member, cname in self.data["ckt_members"]:
            # Only load constants
            if cname!="lconst":
                continue
            const_name, _ = self.cfg["ckt_member_translate"][member]
            # Inline replacement, no constant
            if const_name is None:
                continue
            desc = self.cname[cname][const_name]
            # No verbatim definition, must be dumped from constants_code
            if desc["verbatim"] is None:
                continue
            txt += (" "*ind) + desc["vaname"]+" = "+desc["verbatim"]+";\n"
        
        # Go through code segments
        for tag, func_name in self.cfg["code_segments"]:
            ast = self.data["ast"].get(tag, None)
            if ast is None:
                continue
            func = astlib.func_def(ast, func_name)
            if func is None:
                continue

            if self.debug>0:
                print("  writing code segment", tag, ":", func_name)
            
            # Dump function
            txt += "\n"
            txt += (" "*ind) + "// Tag: "+tag+", function: "+func_name+"\n"
            txt += dumper(func.body) + "\n"

            # Dump custom Verilog-A code
            if (tag, func_name) in self.cfg["va_code"]:
                txt += transform.indent_text(ind, self._translate_to_ns(self.cfg["va_code"][(tag, func_name)]))+"\n"

        # Instance output variables
        if self.debug>0:
            print("  instance output variable assignments")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance output variable computation\n"
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["iname2index"]:
                continue
            ndx = self.data["iname2index"][pname]
            p = self.data["iptab"][ndx]
            if not p["gettable"] or p["ignore"] or p["isAlias"]:
                continue
            if self.debug>0:
                print("    ", pname)
            txt += self._assign_outvar(ind, p, dumper, True)
        
        # Model output variables
        if self.debug>0:
            print("  model output variable assignments")
        
        txt += "\n"
        txt += (" "*ind) + "// Model output variable computation\n"
        for name, entry in self.cname["ipar"].items():
            pname = entry["vaname"]
            if pname not in self.data["mname2index"]:
                continue
            ndx = self.data["mname2index"][pname]
            p = self.data["mptab"][ndx]
            if not p["gettable"] or p["ignore"] or p["isAlias"]:
                continue
            if self.debug>0:
                print("    ", pname)
            txt += self._assign_outvar(ind, p, dumper, False)

        # Conclude analog block
        if self.debug>0:
            print("  conclusion")
        
        ind -= 2
        txt += "\n"
        txt += (" "*ind) + "end\n"

        # Conclude module
        ind -= 2
        txt += (" "*ind) + "endmodule\n"

        # Store for later use
        self.data["output_text"] = txt

        self.data["stats"]["va_size"] = len(txt.splitlines())

        # Dump model
        for output_dir in self.cfg["output_directories"]:
            # Check if it exists and is a directory
            if not os.path.exists(output_dir):
                # Create directory
                os.makedirs(output_dir, exist_ok=True)
            elif not os.path.isdir(output_dir):
                # Skip
                print(output_dir, "is not a directory.")
                sys.exit(1)

            # Dump
            fname = self.cfg["va_file"]
            if self.debug>0:
                print("Dumping", fname, "in", output_dir)
            dest_file = output_dir+"/"+fname
            self.data["dumped_files"].append(dest_file)
            with open(dest_file, "wt", encoding="utf-8") as f:
                f.write(txt)

        return txt
