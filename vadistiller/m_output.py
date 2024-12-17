from pycparser import c_ast

import datetime, os, subprocess
from pprint import pprint 

from . import astlib, transform
from .compiler import dump_c
from .c2va import VADump

class VAOutputMixin:
    # Mapping from C to Verilog-A type
    vaTypeMap = {
        "double": "real", 
        "int": "integer", 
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
        cty = funcdef.decl.type.type.type.names[0]
        if cty != "void":
            txt += (" "*ind)+"analog function "+self.vaTypeMap[cty]+" "+funcdef.decl.type.type.declname+";\n"
        else:
            txt += (" "*ind)+"analog function "+funcdef.decl.type.type.declname+";\n"

        ind += 2

        # Argument declarations
        if len(funcdef.decl.type.args.params)>0:
            txt += (" "*ind)+"input "
            first = True
            for arg in funcdef.decl.type.args.params:
                if not first:
                    txt += ", "
                else:
                    first = False
                txt += arg.name
            txt += ";\n"
            for arg in funcdef.decl.type.args.params:
                cty = arg.type.type.names[0]
                txt += (" "*ind)+self.vaTypeMap[cty]+" "+arg.name+";\n"

        # Local variables declaration
        for name, cty in decls:
            txt += (" "*ind)+self.vaTypeMap[cty]+" "+name+";\n"

        txt += (" "*ind)+"begin\n"
        ind += 2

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

    def _dump_opvar(self, ind, p, cdat):
        """
        Dumps opvar with table entry *p* and C namespace entry *cdat*. 
        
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

        for cname, cn in self.cname[category].items():
            t = self.vaTypeMap[cn["type"]]
            name = cn["vaname"]
            
            # Initialize only given flags
            if "Given" in name:
                txt += (" "*ind) + t + " " + name + " = 0;\n"
            else:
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
        
        for cname, cn in self.cname[category].items():
            t = self.vaTypeMap[cn["type"]]
            name = cn["vaname"]
            
            # Do not initialize locals
            txt += (" "*ind) + t + " " + name
            # txt += (" "*ind) + t + " " + nsname + " = 0"
            txt += ";\n"
        
        return txt

    def _assign_param(self, ind, p, xlat, dumper, isinst=False):
        """
        Dump parameter assignment to structure field. 
        
        Assignment code is taken from parameter table entry *p* 
        and translated using *xlat* variable translators. If this 
        is an instance parameter *isinst* must be set to True. 
        
        *dumper* is the code dumper object. 

        *ind* is the number of indent spaces. 
        """
        txt = ""
        
        pname = p["name"]
        member = p["memberName"]

        if "vascript" in p:
            # If a vascript member is available it is a Verilog-A script that 
            # does the parameter assignment. This script is specified for 
            # grafted parameters. 
            txt = indent_text(ind, p["vascript"])+"\n"
        elif p["script"] is not None:
            # Otherwise, if script member is not None the value variable 
            # and the object variable are obtained
            value_var, object_var, script = p["script"]
            
            # Get the Verilog-A name of the structure field
            nsname = self.cname["inst" if isinst else "mod"][member]["vaname"]
            
            # Handle message output
            self._process_messages(script)

            # Translate block
            fieldxlat = {}
            fieldxlat.update(xlat)

            # Set up structure variable translation and
            # value translation (handles only real and integer SPICE3 values)
            objt = "instance" if isinst else "model"
            fieldxlat.update({
                ("value", "rValue"): pname, 
                ("value", "iValue"): pname, 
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

            # Wrap in if
            out = c_ast.If(c_ast.ID("$param_given("+pname+")"), 
                script, None
            )

            # Cleanup
            self._cleanup_statements(script)

            if self.debug>1:
                print("Parameter", pname, "assignment, AST after translation")
                print(dump_c(script, 2))

            txt += dumper(out) + "\n"
        
        return txt

    def _assign_opvar(self, ind, p, xlat, dumper, isinst=False):
        """
        Dump opvar assignment. 
        
        Assignment code is taken from parameter table entry *p*
        and translated using *xlat* variable translators. If this 
        is an instance parameter *isinst* must be set to True. 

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
            txt = indent_text(ind, p["vascript"])+"\n"
        elif p["script"] is not None:
            # Otherwise, if script member is not None the circuit variable, 
            # the object variable, and the value variable are obtained
            ckt_var, obj_var, val_var, script = p["script"]

            # Handle message output
            self._process_messages(script)

            # Translate block
            fieldxlat = {}
            fieldxlat.update(xlat)
            
            # Set up structure variable translation and
            # value translation (handles only real and integer SPICE3 values)
            fieldxlat.update({
                ("value", "rValue"): pname, 
                ("value", "iValue"): pname
            })
            varxlat = {
                val_var: "value", 
                ckt_var: "circuit", 
                obj_var: "instance" if isinst else "model", 
            }

            ast = script
            if self.debug>1:          
                print("Opvar", pname, "AST before translation")
                print(dump_c(ast, 2))

            # Translate ckt members to $simparam
            self._translate_ckt_simparam(ast, ckt_var)
            
            # Translate struct references
            transform.StructRefTranslator(varxlat, fieldxlat)(ast)

            # Translate states (instance opvars)
            if isinst:
                self._translate_states(ast, ckt_var, obj_var)

            # Translate inputs (instance opvars)
            if isinst:
                self._translate_inputs(ast, ckt_var, obj_var)

            # Cleanup
            self._cleanup_statements(script)

            if self.debug>1:
                print("Opvar", pname, "AST after translation")
                print(dump_c(ast, 2))

            txt = dumper(ast) + "\n"

        return txt


    def va_output(self):
        tstamp = datetime.datetime.now()
        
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
        txt += "// (c)2024 Arpad Buermen. All rights reserved.\n"
        txt += "// \n"
        txt += "// SPICE flavour: "+self.cfg["style"]+"\n"
        txt += "// Version      : "+version+"\n"
        txt += "// Date         : "+tstamp.strftime('%Y-%m-%d %H:%M:%S')+"\n"
        txt += "// Module name  : "+self.cfg["va_module"]+"\n"
        txt += "// \n"

        if "comments" in self.cfg:
            txt += "// Notes:\n"
            for l in self.cfg["comments"].strip().split("\n"):
                txt += "//   "+l+"\n"
            txt += "//\n"
        
        if len(self.data["cp_vars"]) > 0:
            w = max([len(k) for k in self.data["cp_vars"]])
            txt += "// SPICE variable to $simparam mapping\n"
            for k in self.data["cp_vars"]:
                txt += "//   %*s -> %s\n" % (w, k, self.cfg["cp_var_translate"][k])
            
            txt += "//\n"

        if len(self.data["ckt_members"])>0:
            w = max([len(k) for k in self.data["ckt_members"]])
            txt += "// CKTcircuit member mapping\n"
            for k in self.data["ckt_members"]:
                txt += "//   %*s -> %s\n" % (w, k, self.cfg["ckt_member_translate"][k])
            
            txt += "//\n"

        txt += "// Source files and copyright information:\n"
        for tag in self.data["sources_order"]:
            fname = self.data["sources"][tag]
            txt += "//   " + fname + "\n"
            if tag in self.data["credits"]:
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

        # Instance opvars
        if self.debug>0:
            print("  instance opvars")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance opvars\n"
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
            txt += self._dump_opvar(ind, p, cdat)

        # Model opvars
        if self.debug>0:
            print("  model opvars")
        
        txt += "\n"
        txt += (" "*ind) + "// Model opvars\n"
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
            txt += self._dump_opvar(ind, p, cdat)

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
        
        # States
        txt += "\n"
        txt += (" "*ind) + "// States\n"
        txt += self._dump_fields(ind, "state")

        # Local variables
        if self.debug>0:
            print("  local variables")
        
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
            print("  SPICE constants")
        
        txt += "\n"
        txt += (" "*ind) + "// Constants\n"
        ast = self.data["constants_code"]
        dumper.set_indent(ind)
        txt += dumper(ast) + "\n"

        # Analog functions
        txt += "\n"
        txt += (" "*ind) + "// Function definitions\n"
        first = True
        for func in self.data["func_defs"]:
            if not first:
                txt += "\n"
            else:
                first =False
            txt += self._dump_function(ind, func, dumper)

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

        # Variable translator for parameter assignments to structure fields
        xlat = self._variable_translator()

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
            txt += self._assign_param(ind, p, xlat, dumper, True)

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
            txt += self._assign_param(ind, p, xlat, dumper, False)
        
        # Setup
        if self.debug>0:
            print("  device setup")
        
        txt += "\n"
        txt += (" "*ind) + "// Device setup\n"
        ast = self.data["ast"]["devsetup"]
        func = astlib.func_def(ast, self.cfg["setup_func"])
        print(dump_c(func))
        
        txt += dumper(func.body) + "\n"
        # Dump custom Verilog-A setup code (devsetup key in va_code member of config dictionary)
        if "va_code" in self.cfg and "devsetup" in self.cfg["va_code"]:
            txt += indent_text(ind, self.cfg["va_code"]["devsetup"])+"\n"

        # Temp
        if self.debug>0:
            print("  temperature dependence")
        
        txt += "\n"
        txt += (" "*ind) + "// Device temperature dependence\n"
        ast = self.data["ast"]["devtemp"]
        func = astlib.func_def(ast, self.cfg["temp_func"])
        txt += dumper(func.body) + "\n"
        if "va_code" in self.cfg and "devtemp" in self.cfg["va_code"]:
            txt += indent_text(ind, self.cfg["va_code"]["devtemp"])+"\n"

        # Load
        if self.debug>0:
            print("  evaluate and load")
        
        txt += "\n"
        txt += (" "*ind) + "// Device evaluation\n"
        ast = self.data["ast"]["devload"]
        func = astlib.func_def(ast, self.cfg["load_func"])
        txt += dumper(func.body) + "\n"
        if "va_code" in self.cfg and "devload" in self.cfg["va_code"]:
            txt += indent_text(ind, self.cfg["va_code"]["devload"])+"\n"

        # Noise
        if "devnoise" in self.data["ast"]:
            if self.debug>0:
                print("  noise model")
        
            txt += "\n"
            txt += (" "*ind) + "// Device noise evaluation\n"
            ast = self.data["ast"]["devnoise"]
            func = astlib.func_def(ast, self.cfg["noise_func"])
            txt += dumper(func.body) + "\n"
            if "va_code" in self.cfg and "devnoise" in self.cfg["va_code"]:
                txt += indent_text(ind, self.cfg["va_code"]["devnoise"])+"\n"

        # Instance opvars
        if self.debug>0:
            print("  instance opvar assignments")
        
        txt += "\n"
        txt += (" "*ind) + "// Instance opvar computation\n"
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
            txt += self._assign_opvar(ind, p, xlat, dumper, True)
        
        # Model opvars
        if self.debug>0:
            print("  model opvar assignments")
        
        txt += "\n"
        txt += (" "*ind) + "// Model opvar computation\n"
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
            txt += self.assign_opvar(ind, p, dumper, False)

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

        # Dump model
        for output_dir in self.cfg["output_directories"]:
            # Check if it exists and is a directory
            if not os.path.isdir(output_dir):
                # Skip
                continue
            # Dump
            fname = self.cfg["va_file"]
            if self.debug>0:
                print("Dumping", fname, "in", output_dir)
            dest_file = output_dir+"/"+fname
            self.data["dumped_files"].append(dest_file)
            with open(dest_file, "wt", encoding="utf-8") as f:
                f.write(txt)

        return txt
