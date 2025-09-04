# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast
from .astlib import *
from . import transform, compiler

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

        # Map ckt structure members
        for member, cname in self.cfg["va_uses_ckt_member"]:
            # Get descriptor
            if member not in self.cfg["ckt_member_translate"]:
                continue
            tpl = self.cfg["ckt_member_translate"][member]
            const_name, xl = tpl[:2]
            
            # If no const_name, skip it
            if const_name is None:
                continue
                
            # Check for redefinition
            if const_name in self.cname[cname]:
                if self.cname[cname][const_name]["verbatim"] != xl:
                    raise Exception("Redefinition of constant "+const_name)
            
            # Register in C namespace
            tag = self._c_add(cname, const_name, { "type": "double", "verbatim": xl })
            if tag is None:
                raise Exception("Failed to register ckt member "+member+" in "+cname)

            # Register vaname
            vaname = self._va_add(cname, tag)

            # Make sure it is dumped (mark it as encountered)
            self.data["ckt_members"].add((member,cname))

        # Map state vector entries
        for name, data in self.cname["state"].items():
            self._va_add("state", name)

        # Map structure fields
        for cname, _ in self.cfg["structures"].items():
            for name, data in self.cname[cname].items():
                self._va_add(cname, name)

        # Map instance structure fields
        #for name, data in self.cname["inst"].items():
        #    self._va_add("inst", name)

        # Map model structure fields
        #for name, data in self.cname["mod"].items():
        #    self._va_add("mod", name)

        # Internal nodes will be mapped by process_setup()
        # Local variables will be mapped by _process_local_declarations()

        # Parameter given flags are not added. We use $param_given() instead. 

    def _c_assign_index(self, cname, name):
        """
        Assign an occurrence index to a name in namespace cname. 
        
        Indices start at 0. 
        
        Used for assigning indices to local variables with the same 
        name declared in different blocks of C code.  
        """
        key =(cname, name)
        if key not in self.oindex:
            self.oindex[key] = 0
        else:
            self.oindex[key] += 1
        
        return self.oindex[key]

    def _c_add(self, cname, name, data, with_index=False):
        """
        Add *name* to *cname* C namespace. 

        *data* is the data to store under *name*. It is a dictionary 
        with a mandatory member named type. Possible values of type 
        are int, double, and node. 

        If *with_index* is True and index is assigned to name to 
        disambiguate multiple entries in the namespace. 

        Return *name* if *with_index* is False or (*name*, index).
        Return None on failure. 
        
        The caller is the one that is supposed to panic on conflict. 

        Also return None if type is not present or has an unsupported 
        value. 
        """
        if with_index:
            ndx = self._c_assign_index(cname, name)
            key = (name, ndx)
        elif name in self.cname[cname]:
            return None
        else:
            key = name

        if "type" not in data:
            return None
        
        if data["type"] not in ["int", "double", "node", "char*"]:
            return None

        self.cname[cname][key] = data
        return key

    def _c_remove(self, cname, name):
        """
        Remove *name* from *cname* C namespace. 

        *name* can also be a tuple (*name*, index). 
        """
        if name in self.cname[cname]:
            del self.cname[cname][name]
    
    def _va_comp_check(self, name, n=None):
        """
        Check if all VA names of the form *name*_number where
        number is 0..n-1 are not taken. 

        If *n* is None checks if the name is not taken. 

        Returns None if there is not conflict. 

        In case of conflict returns existing VA name. 
        """
        if n is None:
            return name if name in self.vanames else None

        for ii in range(n):
            comp = name + "_" + str(n)
            if comp in self.vanames:
                return comp

        return None

    def _va_add(self, cname, name):
        """
        Add value named *name* with description *data* from C namespace 
        *cname* to Verilog-A namespace. 

        *name* can also be a tuple (*name*, index) for namespaces where 
        multiple occurrences of same name are allowed (local variables). 

        *name* is a string, except for local variables where it is a tuple 
        (name, index). 

        In case of conflict, add prefix if available in self.prefix to form 
        a new Verilog-A name <prefix>_<name>. In case of local variables 
        the prefixed form is <prefix>_<name> if there is only one variable 
        with such name in the namespace. Otherwise, it is <prefix><index>_<name>. 

        For each Verilog-A name a tuple (*cname*, *name*) is stored. 

        In the C namespace a dictionary entry named vaname is added holding 
        the Verilog-A name corresponding to the C namespace name. 

        If conflict cannot be resolved, panic. 

        Returns Verilog-A name. 
        """
        if isinstance(name, tuple):
            vaname, ndx = name
        else:
            vaname = name
            ndx = None

        # Is it an array
        size = self.cname[cname][name].get("dim", None)
        prefix = self.prefix[cname] if cname in self.prefix else None
        # Do we need disambiguation? 
        # if vaname in self.vanames:
        existing = self._va_comp_check(vaname, size)
        if existing is not None:
            # Can we disambiguate? 
            if prefix is not None:
                # Add prefix
                if ndx is not None:
                    # Do we need index in VA name 
                    # (i.e. are there multiple variants of name in namespace)
                    if self.oindex[(cname,vaname)]==0:
                        vaname = prefix+"_"+vaname
                    else:
                        vaname = prefix+str(ndx)+"_"+vaname
                else:
                    vaname = prefix+"_"+vaname

        # if vaname in self.vanames:
        existing = self._va_comp_check(vaname, size)
        if existing is not None:
            data = self.vanames[existing]
            if size is None:
                raise Exception("Symbol "+vaname+" conflicts with an existing symbol "+data[1]+" from C namespace "+data[0])
            else: 
                raise Exception("Symbol "+vaname+", array size="+str(size)+" conflicts with an existing symbol "+data[1]+" from C namespace "+data[0])
        
        self.vanames[vaname] = (cname, name)
        if self.debug>0:
            typename = self.cname[cname][name]["type"]
            if size is None:
                print("  Adding VA identifier "+cname+":"+str(name), "->", vaname, "("+typename+")")
            else:
                print("  Adding VA identifier "+cname+":"+str(name), "array size=",str(size), "->", vaname, "("+typename+")")
        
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

    def _resolve_to_va(self, cname, name, index=None):
        """
        Resolves tuples of the form (cname, name) or (cname, name, index) 
        into Verilog-A names. 
        """
        ns = self.cname[cname]
        if index is None:
            return ns[name]["vaname"]
        else:
            return ns[(name, index)]["vaname"]
            
    def _process_local_declarations(self, func, cname):
        """
        Looks for local variable declarations in *func*. 
        Adds them to C namespace *cname*. 
        """
        # Collect all local variables that need renaming
        # Collect tuples of the form where name is not equal to vaname
        # (name, vaname, block, depth)
        torename = []

        # TODO: find all declarations and blocks, add variable to VA namespace, 
        #       record pairs where name clash is detected along with 
        #       block depth and new name. 
        #       Start with deepest blocks, replace old name with new name. 
        # Add namespace if needed, set its prefix to cname
        if cname not in self.cname:
            self.cname[cname] = {}
            self.prefix[cname] = cname

        # Enumerate blocks, start with 1
        blk_ndx = 1 # len(self.cname[cname])+1
        # Find all blocks
        for (blk, _, hist) in Hierarchy(func).matches(
            lambda node: isinstance(node, c_ast.Compound)
        ):
            # Get block depth
            depth = len(hist)

            # Catch all declarations
            xlator = {}
            for ii, stmt in enumerate(blk.block_items):
                name = None
                type_name = None
                size = None
                if (
                    isinstance(stmt, c_ast.Decl) and
                    isinstance(stmt.type, c_ast.TypeDecl) and
                    isinstance(stmt.type.type, c_ast.IdentifierType)
                ):
                    # Scalar
                    name = stmt.name
                    type_name = stmt.type.type.names
                elif (
                    isinstance(stmt, c_ast.Decl) and
                    isinstance(stmt.type, c_ast.ArrayDecl) and
                    isinstance(stmt.type.type, c_ast.TypeDecl)
                ):
                    # Array
                    name = stmt.name
                    type_name = stmt.type.type.type.names
                    size = int(stmt.type.dim.value)
                
                if name is not None and isinstance(type_name, list):    
                    # Unwrap
                    type_name = type_name[0]
                    # Leave unknown types unchanged
                    # This will sooner or later result in an error and the user 
                    # will have to do something about those declarations manually. 
                    if type_name not in [ "int", "double" ]:
                        continue
                    
                    # Add to namespace, disambiguate with index
                    if size is None: 
                        key = self._c_add(cname, name, { "type": type_name, "block": blk_ndx }, with_index=True)
                    else:
                        key = self._c_add(cname, name, { "type": type_name, "block": blk_ndx, "dim": size }, with_index=True)
                    
                    # Now add to Verilog-A namespace
                    vaname = self._va_add(cname, key)
                    
                    # Remove declaration, replace with initialization
                    # Array initialization is not handled at this time
                    if stmt.init is not None:
                        blk.block_items[ii] = c_ast.Assignment("=", 
                            c_ast.ID(vaname), stmt.init
                        )
                    else:
                        blk.block_items[ii] = c_ast.EmptyStatement()

                    # Create translator if needed
                    if vaname != name:
                        # Add to list for renaming
                        torename.append((name, vaname, blk, depth))

            
            blk_ndx += 1 

        # Sort candidates for renaming, deepest first
        torename = sorted(torename, key=lambda x: x[3], reverse=True)
        
        # Do the renaming
        for name, vaname, blk, _ in torename:
            xlator = { name: vaname }
            transform.VariableTranslator(xlator)(blk)
            
        # Move assignments from assignments 
        # (initializers are not handled at load time)
        transform.move_assignments_from_assignments(func)
        
        # Graft stuff (local variables)
        if cname in self.cfg["graft_cname"]:
            self._graft_fields(self.cfg["graft_cname"][cname], cname, map_now=True)
