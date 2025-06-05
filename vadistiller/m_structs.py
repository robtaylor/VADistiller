# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from pycparser import c_ast
from pprint import pformat
from textwrap import indent

from .astlib import *

class StructsMixin:
    def process_defs(self, tag="defs"):
        """
        *tag* is the tag given to device definitions file at load. 
        """
        if self.debug>0:
            print("Processing structures")
        
        # Get raw devdefs.h
        raw_devdefs = self.data["raw"][tag]
        ppfile = self.data["preproc"][tag]
        ast = self.data["ast"][tag]

        # Find GENmodel struct
        (genm_struct, _, _) = Hierarchy(ast).first(lambda node: isinstance(
            node, c_ast.Struct) and 
            node.name==self.cfg["genmodel_struct"] and 
            node.decls is not None and 
            len(node.decls)>0
        )

        # Find index of model type field
        (node, placement, _) = Hierarchy(genm_struct).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name=="GENmodType"
        )
        model_type_field_index = placement.ndx

        # Find index of model name field
        (node, placement, _) = Hierarchy(genm_struct).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name=="GENmodName"
        )
        model_name_field_index = placement.ndx
        
        # Find GENinstance struct
        (geni_struct, _, _) = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.Struct) and 
            node.name==self.cfg["geninstance_struct"] and 
            node.decls is not None and 
            len(node.decls)>0
        )
        
        # Find index of state field
        (node, placement, _) = Hierarchy(geni_struct).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name=="GENstate"
        )
        state_field_index = placement.ndx

        # Find index of instance name field
        (node, placement, _) = Hierarchy(geni_struct).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name=="GENname"
        )
        instance_name_field_index = placement.ndx

        # Find index of first node field
        (node, placement, _) = Hierarchy(geni_struct).first(
            lambda node: isinstance(node, c_ast.Decl) and 
            node.name=="GENstate"
        )
        # Next field after GENstate is the first terminal (GENnode1 in SPICE3)
        first_node_field_index = placement.ndx+1

        # Get instance structure declaration
        _, _, tag, struct_name = self.cfg["structures"]["inst"]
        tag_ast = self.data["ast"][tag]
        instance_struct, _ = find_struct_or_typedef_decl(tag_ast, struct_name)
        
        # Get state field name
        if self.cfg["style"] == "ngspice":
            # For ngspice extract the state member name from the macro
            pat = re.compile(
                r"^\s*\#define\s+(\S+)\s+(\S+)", 
                flags=re.MULTILINE
            )
            results = pat.findall(raw_devdefs)
            self.data["state_field_name"] = None
            for name, define in results:
                if "GENstate" in define:
                    self.data["state_field_name"] = name
                    break
        else:
            self.data["state_field_name"] = instance_struct.decls[state_field_index].name
        if self.debug>0:
            print("  State field name:", self.data["state_field_name"])

        # Get instance name field name
        self.data["instance_name_field_name"] = instance_struct.decls[instance_name_field_index].name
        if self.debug>0:
            print("  Instance name field name (SPICE3):", self.data["instance_name_field_name"])

        # Get terminals
        terminal_fields = []
        node_field_to_va = {}
        if self.cfg["style"] == "ngspice":
            ii = 1
        else:
            ii = first_node_field_index
        for ndx, terminal in enumerate(self.cfg["terminals"]):
            self._c_add("node", terminal, { "index": ndx, "type": "node" })
            fldname = instance_struct.decls[ii].name
            terminal_fields.append(fldname)
            node_field_to_va[fldname] = terminal
            # Remove instance field  for the terminal (not ngspice)
            # At this point it is not mapped to Verilog-A namespace 
            # so there is noting to remove from there. 
            if self.cfg["style"] != "ngspice":
                self._c_remove("inst", fldname)
            ii += 1
        self.data["terminal_fields"] = set(terminal_fields)
        self.data["node_field_to_va"] = node_field_to_va
        if self.debug>0:
            print("  Terminal fields (unordered):", self.data["terminal_fields"])
            print("  Node fields to VA translator:")
            print(indent(pformat(self.data["node_field_to_va"]), " "*4))

        # Extract state defines from raw header with indices
        pat = re.compile(
            r"^\s*\#define\s+(\S+)\s+("+self.data["state_field_name"]+r"\s*\+\s*)([1-9][0-9]*|0)", 
            flags=re.MULTILINE
        )
        results = pat.findall(raw_devdefs)
        
        # Need to catch ignored states here because Berkeley developers 
        # tries to squeeze out a few bytes of storage and used the same 
        # states slot for two different things (e.g. charge and sensitivity). 
        # The state that is defined later overwrites the earlier state 
        # definition. If we put the later state on ignore it will still 
        # overwrite the earlier definition, unless we catch it here. 
        ignore_state_patterns = self.cfg["ignore"].get("state", [])
        state_defs = {}
        ignored_states = {}
        for name, pfx, ndx in results:
            ii = int(ndx)
            if any([ 
                p.match(name) if not isinstance(p, tuple) 
                else p[0].match(name) and p[1]==ndx 
                for p in ignore_state_patterns 
            ]):
                if self.debug>0:
                    print("  Ignoring state", name, "with index", ndx)
                ignored_states[ii] = (name.strip(), (pfx+ndx).strip())
                continue
            state_defs[ii] = (name.strip(), (pfx+ndx).strip())

        # Extract state define without index (index is 0) from raw header
        pat = re.compile(
            r"^\s*\#define\s+(\S+)\s+("+self.data["state_field_name"]+r"\s*)(/.*)?$", 
            flags=re.MULTILINE
        )
        tmp = pat.findall(raw_devdefs)
        
        # Add to list of state defines
        if len(tmp)==1:
            name, pfx, _ = tmp[0]
            if any([ 
                p.match(name) if not isinstance(p, tuple) 
                else p[0].match(name) and p[1]==0 
                for p in ignore_state_patterns 
            ]):
                if self.debug>0:
                    print("  Ignoring state", name, "with index", 0)
                ignored_states[0] = (name.strip(), pfx.strip())
            else:
                state_defs[0] = (name.strip(), pfx.strip())
        elif len(tmp)>1:
            print(tmp)
            raise Exception("Multiple states with zero index defined")

        # Store ignored states so that we can remove assignments to them later
        self.data["ignored_states"] = ignored_states

        # Register states (the ones that were not ignored)
        keys = list(state_defs.keys())
        keys.sort()
        for ndx in keys:
            (name, _) = state_defs[ndx]
            self.cname["state"][name] = { "index": ndx, "type": "double" }
            if self.debug>0:
                print("  Adding state", name)
            
        # Get model type field name
        self.data["model_type_field_name"] = instance_struct.decls[model_type_field_index].name

        # Get model name field name
        self.data["model_name_field_name"] = instance_struct.decls[model_name_field_index].name

        self.data["state_defs"] = state_defs

        if self.debug>0 and len(state_defs)>0:
            print("  State fields:")
            print(indent(pformat(state_defs), " "*4))

    def load_structs(self):
        """
        Loads structs listed in cfg["structures"]. 
        Ignores entries listed in cfg["ignore"]. 
        Grafts C namespace entries listed in cfg["graft_cname"]. 
        Catalogues collected entries in a C namespace. 
        """
        for cname, info in self.cfg["structures"].items():
            descr_name, pfx, tag, struct_name = info
            print("  Processing structure:", descr_name, "named", struct_name)
            
            # Add disambiguation prefix
            if pfx in self.prefix:
                # Already there
                print("  Tag", tag, "disambiguation prefix changed from", self.prefix[tag], "to", pfx)
            self.prefix[tag] = pfx

            # Get tag AST
            tag_ast = self.data["ast"][tag]

            # Get struct AST
            ast, _ = find_struct_or_typedef_decl(tag_ast, struct_name)

            # Get ignore patterns
            ignore_patterns = self.cfg["ignore"].get(cname, [])

            # Collect entries
            for ii, decl in enumerate(ast.decls):
                # Flag fields are ignored by default
                if (
                    isinstance(decl.type, c_ast.TypeDecl) and
                    isinstance(decl.type.type, c_ast.IdentifierType)
                ):
                    name = decl.name
                    type_name = decl.type.type.names

                    if not isinstance(type_name, list):
                        print("    Ignoring", cname, "field", name, "due to unsupported type")
                        continue
                    
                    # Unwrap
                    type_name = type_name[0]
                    if type_name not in [ "int", "double" ]:
                        if self.debug>0:
                            print("    Ignoring", cname, "field", name, "due to unsupported type")
                        continue
                    
                    # Check for ignore
                    if any([p.match(name) for p in ignore_patterns]):
                        print("    Ignoring", cname, "field", name, "because it matches an ignore pattern")
                        continue

                    if self.debug>0:
                        print("    Adding", cname, "field", name, "of type", type_name)
                    self._c_add(cname, name, { "type": type_name })

            # Graft entries
            if cname in self.cfg["graft_cname"]:
                self._graft_fields(self.cfg["graft_cname"][cname], cname)

    def _process_struct_fields(self, struct, c_namespace):
        """
        Collect model and instance data structure fields from ast *struct*. 
        Collects only int and double fields. These fields will later 
        be mapped into Verilog-A namespace. 

        The fields are catalogued in C namespace *c_namespace*. 
        """
        # Collect model and instance structure fields (only int and double)
        for ii, decl in enumerate(struct.decls):
            # Flag fields are ignored by default
            if (
                isinstance(decl.type, c_ast.TypeDecl) and
                isinstance(decl.type.type, c_ast.IdentifierType)
            ):
                name = decl.name
                type_name = decl.type.type.names
                if not isinstance(type_name, list):
                    print("  Ignoring", c_namespace, "field", name, "due to unsupported type")
                # Unwrap
                type_name = type_name[0]
                if type_name not in [ "int", "double" ]:
                    if self.debug>0:
                        print("  Ignoring", c_namespace, "field", name, "due to unsupported type")
                    continue
                else:
                    if self.debug>0:
                        print("  Adding", c_namespace, "field", name, "of type", type_name)
                    self._c_add(c_namespace, name, { "type": type_name })

    def _graft_fields(self, grafts, cname, warn=True, map_now=False):
        """
        Graft structure fields specified in *grafts* into namespace *cname*. 

        *grafts* is a list of tuples with members:
          * type name (int, double)
          * field name
          * dimension for arrays (None for scalars)
          * optional block index (None means no index)
          * optional initializer (None means no initializer)
        
        If *warn* is False does not warn when replacing an existing field. 
        """
        for graft in grafts:
            type_name, name = graft[:2]
            dim = None
            ndx = None
            init = None
            if len(graft)>2:
                dim = graft[2]
            if len(graft)>3:
                ndx = graft[3]
            if len(graft)>4:
                init = graft[4]

            key = name if ndx is None else (name, ndx)
            if name in self.cname[cname]:
                if self.debug>0 and warn:
                    print("  Warning: replacing an existing field", key, "in", cname)
            if self.debug>0:
                print("  Grafting field", key, "of type", type_name, "dim=", dim, "into", cname, "init=", init)

            content = { "type": type_name }
            if dim is not None:
                content["dim"] = dim
            if init is not None:
                content["init"] = init
                
            self.cname[cname][key] = content

            # Map to VA namespace now
            if map_now:
                vaname = self._va_add(cname, key)
                if warn:
                    if isinstance(name, tuple) and vaname!=name[0]:
                        print("Warning: grafted field name changed "+name[0]+" -> "+vaname)
                    elif not isinstance(name, tuple) and vaname!=name[1]:
                        print("Warning: grafted field name changed "+name+" -> "+vaname)
            