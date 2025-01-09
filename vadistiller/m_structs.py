import re
from pycparser import c_ast
from pprint import pprint

from .astlib import *

class StructsMixin:
    def process_structs(self, tag="defs"):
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

        # Find device instance structure declaration
        instance_struct, _ = find_struct_or_typedef_decl(ast, self.cfg["instance_struct"])
        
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
            pprint(self.data["node_field_to_va"], indent=4)

        # Extract state defines from raw header with indices
        pat = re.compile(
            r"^\s*\#define\s+(\S+)\s+("+self.data["state_field_name"]+r"\s*\+\s*)([1-9][0-9]*)", 
            flags=re.MULTILINE
        )
        results = pat.findall(raw_devdefs)
        
        state_defs = {}
        for name, pfx, ndx in results:
            ii = int(ndx)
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
            state_defs[0] = (name.strip(), pfx.strip())
        elif len(tmp)>1:
            print(tmp)
            raise Exception("Multiple states with zero index defined")
            
        # Register states
        keys = list(state_defs.keys())
        keys.sort()
        for ndx in keys:
            (name, _) = state_defs[ndx]
            ignore = False
            for pat in self.cfg["ignore"].get("state", []):
                if pat.match(name) is not None:
                    print("  Ignoring state field", name)
                    ignore = True
                    break
            if ignore:
                continue
            self.cname["state"][name] = { "index": ndx, "type": "double" }
            
        # Find device model structure declaration
        model_struct, _ = find_struct_or_typedef_decl(ast, self.cfg["model_struct"])
        
        # Get model type field name
        self.data["model_type_field_name"] = instance_struct.decls[model_type_field_index].name

        # Get model name field name
        self.data["model_name_field_name"] = instance_struct.decls[model_name_field_index].name

        # Collect model and instance structure fields (only int and double)
        self._process_struct_fields(model_struct, "mod")
        self._process_struct_fields(instance_struct, "inst")

        # Graft instance and model fields
        if "graft_model_fields" in self.cfg:
            self._graft_fields(self.cfg["graft_model_fields"], "mod")
        if "graft_instance_fields" in self.cfg:
            self._graft_fields(self.cfg["graft_instance_fields"], "inst")
                
        self.data["state_defs"] = state_defs

        if self.debug>0 and len(state_defs)>0:
            print("  State fields:")
            pprint(state_defs, indent=4)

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

    def _graft_fields(self, grafts, cname):
        """
        Graft structure fields specified in *grafts* into namespace *cname*. 

        *grafts* is a list of tuples with members:
          * type name (int, double)
          * field name
        """
        for type_name, name in grafts:
            if name in self.cname[cname]:
                if self.debug>0:
                    print("  Warning: replacing an existing field", name, "in", cname)
            if self.debug>0:
                print("  Grafting field", name, "of type", type_name, "into", cname)
            
            self.cname[cname][name] = { "type": type_name }
            

    
