from pycparser import c_ast
from .astlib import *
from . import transform

class VANamespaceMixin:
    def map_names_to_verilog_a(self):
        if self.debug>0:
            print("Mapping C names into Verilog-A namespace")
        
        # Map terminals
        for name, data in self.cname["node"].items():
            self._va_add("node", name)
        
        # Map instance parameters
        for name, data in self.cname["ipar"].items():
            self._va_add("ipar", name)

        # Map model parameters
        for name, data in self.cname["mpar"].items():
            self._va_add("mpar", name)

        # Map state vector entries
        for name, data in self.cname["state"].items():
            self._va_add("state", name)

        # Map instance structure fields
        for name, data in self.cname["inst"].items():
            self._va_add("inst", name)

        # Map model structure fields
        for name, data in self.cname["mod"].items():
            self._va_add("mod", name)

        # Internal nodes will be mapped by process_setup()
        # Local variables will be mapped by _process_local_declarations()

        # Parameter given flags are not added. We use $param_given() instead. 

    def _c_add(self, cname, name, data):
        """
        Add *name* to *cname* C namespace. 

        *data* is the data to store under *name*. It is a dictionary 
        with a mandatory member named type. Possible values of type 
        are int, double, and node. 

        Return True if added successfully, False on conflict. 
        The caller is the one that is supposed to panic on conflict. 

        Also return False if type is not present or has an unsupported 
        value. 
        """
        if name in self.cname[cname]:
            return False

        if "type" not in data:
            return False
        
        if data["type"] not in ["int", "double", "node"]:
            return False

        self.cname[cname][name] = data
        return True

    def _c_remove(self, cname, name):
        """
        Remove *name* from *cname* C namespace. 
        """
        if name in self.cname[cname]:
            del self.cname[cname][name]

    def _va_add(self, cname, name):
        """
        Add value named *name* with description *data* from C namespace 
        *cname* to Verilog-A namespace. 

        *name* is a string, except for local variables where it is a tuple 
        (name, block index). 

        In case of conflict, add prefix if available in self.prefix to form 
        a new Verilog-A name <prefix>_<name>. In case of local variables 
        the prefixed form is <prefix><block index>_<name>. 

        For each Verilog-A name a tuple (*cname*, *name*) is stored. 

        In the C namespace a dictionary entry named vaname is added holding 
        the Verilog-A name corresponding to the C namespace name. 

        If conflict cannot be resolved, panic. 

        Returns Verilog-A name. 
        """
        if isinstance(name, tuple):
            vaname, block_ndx = name
        else:
            vaname = name
            block_ndx = None

        prefix = self.prefix[cname] if cname in self.prefix else None
        if vaname in self.vanames:
            if prefix is not None:
                # Add prefix
                if block_ndx is not None:
                    vaname = prefix+str(block_ndx)+"_"+vaname
                else:
                    vaname = prefix+"_"+vaname

        if vaname in self.vanames:
            data = self.vanames[vaname]
            raise Exception("Symbol "+vaname+" conflicts with an existing symbol "+data[1]+" from C namespace "+data[0])
        
        self.vanames[vaname] = (cname, name)
        if self.debug>0:
            typename = self.cname[cname][name]["type"]
            print("  Adding VA identifier "+cname+":"+str(name), "->", vaname, "("+typename+")")
        
        self.cname[cname][name]["vaname"] = vaname
        
        return vaname

    def _va_remove(self, vaname):
        """
        Remove Verilog-A name *vaname* from Verilog-A and C namespaces. 
        """
        if vaname in self.vanames:
            (cname, name) = self.vanames[vaname]
            del self.vanames[vaname]

            if self.debug>0:
                print("  Removed Verilog-A name", vaname, " : ", cname+":"+str(name))
            
            if name in self.cname[cname]:
                del self.cname[cname][name]

    def _process_local_declarations(self, func, cname):
        """
        Looks for local variable declarations in *func*. 
        Adds them to C namespace *cname*. 
        """
        # Add namespace if needed, set its prefix to cname
        if cname not in self.cname:
            self.cname[cname] = {}
            self.prefix[cname] = cname

        # Enumerate blocks, start with 1
        blk_ndx = len(self.cname[cname])+1
        # Find all blocks
        for (blk, _, _) in Hierarchy(func).matches(
            lambda node: isinstance(node, c_ast.Compound)
        ):
            # Catch all declarations
            xlator = {}
            for ii, stmt in enumerate(blk.block_items):
                if (
                    isinstance(stmt, c_ast.Decl) and
                    isinstance(stmt.type, c_ast.TypeDecl) and
                    isinstance(stmt.type.type, c_ast.IdentifierType)
                ):
                    name = stmt.name
                    type_name = stmt.type.type.names
                    if not isinstance(type_name, list):
                        continue
                    # Unwrap
                    type_name = type_name[0]
                    # Leave unknown types unchanged
                    # This will sooner or later result in an error and the user 
                    # will have to do something about those declarations manually. 
                    if type_name not in [ "int", "double" ]:
                        continue
                    
                    # Add to namespace
                    self.cname[cname][(name, blk_ndx)] = { "type": type_name }
                    
                    # Now add to Verilog-A namespace
                    vaname = self._va_add(cname, (name, blk_ndx))
                    
                    # Remove declaration, replace with initialization
                    if stmt.init is not None:
                        blk.block_items[ii] = c_ast.Assignment("=", 
                            c_ast.ID(vaname), stmt.init
                        )
                    else:
                        blk.block_items[ii] = c_ast.EmptyStatement()

                    # Create translator if needed
                    if vaname != name:
                        xlator[name] = vaname
                    
            # Translate variables in this block
            xlator = transform.VariableTranslator(xlator)
            xlator(blk)

            blk_ndx += 1 
    
