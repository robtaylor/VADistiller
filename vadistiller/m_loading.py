# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import subprocess, os, re
from pycparser import c_ast

from .astlib import *
from . import evaluate, transform, compiler

class LoadingMixin:
    def read_file(self, filename):
        """
        Read a file, return as string.  
        """
        with open(filename) as f:
            raw = f.read()
        return raw

    def extract_credits(self, str):
        """
        Extract credits from file. Return list of strings. 
        """
        pat = re.compile(r"/\*(?:.|[\r\n])*?\*/", re.MULTILINE)
        results = pat.findall(str)
        results = list(filter(lambda s: "pyright" in s or "icensed" in s, results))
        # First match and optional second match
        have_matches = 0
        rows_out = []
        for res in results:
            # Split to rows, remove /*** and ***/ rows
            rows = res.split("\n")
            if have_matches==0:
                # Empty rows array, skip
                if len(rows)<1:
                    continue
                
                # First match must start with "/***" or "/* *"
                if rows[0].startswith("/***"):
                    # The usual credits
                    # Have first match, drop concluding comment
                    rows_out.extend(list(filter(lambda s: not s.endswith("*/"), rows[1:])))
                    have_matches += 1
                elif rows[0].startswith("/* *"):
                    # BSIM4
                    rows[0] = "  "+rows[0][2:]
                    rows_out.append(rows[0])
                    rows_out.extend(list(filter(lambda s: not s.endswith("*/"), rows[1:])))
                    rows[-1] = rows[-1][:-1]
                    rows_out.append(rows[-1])
                    have_matches += 1
                elif rows[0].startswith("/*"):
                    # JFET2
                    rows_out.extend(list(filter(lambda s: not s.endswith("*/"), rows[1:])))
                    have_matches += 1
            elif have_matches==1:
                # Second match must contain "Licensed" in second row
                rows_out.extend(list(filter(lambda s: not s.endswith("*/"), rows[1:])))
                have_matches += 1
            
            # Just the first two matches
            if have_matches>1:
                break
            
        return rows_out
        
    def preprocess(self, filename=None, string=None):
        """
        Preprocess a source file or a string. Use the cpp C preprocessor. 
        Return preprocessed file/string as a string. 
        """
        # Prepare include paths and macro defines
        paths = [ "-I"+self.cfg["sources"]+"/"+p for p in self.cfg["header_path"] ]
        defs = [ "-D"+d if v is None else "-D"+d+"="+v for d, v in self.cfg["defines"].items() ]
        
        if string is None:
            cmdline = ["cpp", "-E", "-std=c99", "-I"+self.cfg["fake_libc"]]+paths+defs+[filename]
            result = subprocess.run(cmdline, capture_output=True)
        else:
            cmdline = ["cpp", "-E", "-std=c99", "-I"+self.cfg["fake_libc"]]+paths+defs
            result = subprocess.run(cmdline, capture_output=True, input=bytes(string, 'utf-8'))
        if result.returncode==0:
            return result.stdout.decode("utf-8")
        else:
            # Panic
            print(result.stderr)
            raise Exception("Panic: preprocessing failed.")

    def load(self, file, tag, raw_patches=[], tree_patches=[]):
        """
        Load a *file*. Tag it with *tag*. 

        * Store source under *tag*. 
        * Extract credits, store them under *tag*. 
        * Apply *raw_patches* to the raw sources. 
          *raw_patches* is a list of pairs where first member is the original
          code and the second member is the code to replace it with. 
          *raw_patches* operate on the raw C code before preprocessing. 
        * Append *tree_patches* wrapped in function so that they will be parsed later. 
          *tree_patches* is a list of pairs where the first member is the code 
          to be replaced while the second member is the code to replace it with. 
          The ASTs of both are extracted after parsing. *tree_patches* operate 
          on ASTs. 
          The function names are of the form internalVAtreePatch<patch_number>. 
          The function body contains two compound statement. The first one is the 
          code to replace and the second one is the code to replace it with. 
          Compiled tree patches for each *tag* are stored in distiller's data. 
          Tree patches are applied later on request. 
        * Preprocess the patched sources. Store preprocessed sources under *tag*. 
        * Parse the preprocessed sources. Store the AST under *tag*. 
        * Extract ASTs of *tree_patches*. 
        * Replace enums with integer constants. 
        * Split chain assignments. 
        """
        print("Loading file", file, end="")
        
        self.data["sources"][tag] = file
        self.data["sources_order"].append(tag)
        
        fname = self.cfg["sources"]+"/"+self.cfg["devices_directory"]+"/"+file

        # Extract directory
        fdir = os.path.dirname(fname)

        # Load raw file
        raw = self.read_file(fname)
        self.data["raw"][tag] = raw

        # Count lines of input source
        self.data["source_length"][tag] = len(raw.splitlines())
        print(",", self.data["source_length"][tag], "lines")

        # Extract credits
        cred = self.extract_credits(raw)
        if len(cred)>0:
            self.data["credits"][tag] = cred
            
        # Do the patching
        for atpatch, (old, new) in enumerate(raw_patches):
            match_cnt = 0
            while True:
                # TODO: better matching that ignores spaces, tabs, and newlines
                matcher = difflib.SequenceMatcher(
                    a=raw, b=old, autojunk=False
                )
                m = matcher.find_longest_match()
                
                n = len(old)
                if m.size == n:
                    # Apply patch
                    a = m.a
                    raw = raw[:a] + new + raw[a+n:]
                    match_cnt += 1
                else:
                    break
            
            if match_cnt==0:
                raise Exception("Raw patch #"+str(atpatch)+" failed on "+tag)

        # Attach dummy functions holding tree patches
        # We need to do this for these pathes to receive 
        # the same preprocessing as the source code
        # We add dummy functios names internalVAtreePatch
        for ndx, (p, pn) in enumerate(tree_patches):
            raw = raw + "void internalVAtreePatch"+str(ndx)+"() { {"+p+"} {"+pn+"} }\n"

        # Go to directory, preprocess string there so that relative paths in includes will work
        atdir = os.getcwd()
        os.chdir(fdir)
        pp = self.preprocess(string=raw)
        os.chdir(atdir)
        self.data["preproc"][tag] = pp
        if "debug" in self.cfg and self.cfg["debug"]>0:
            print(pp)
        
        # Parse
        ast = compiler.ccfile(pp)
        self.data["ast"][tag] = ast

        # Extract compiled tree patches (tree fragments to replace)
        tplist = []
        for ndx, (p, nt) in enumerate(tree_patches):
            node, placement, _ = Hierarchy(ast).first(
                lambda node: isinstance(node, c_ast.FuncDef) and
                node.decl.name == "internalVAtreePatch"+str(ndx)
            )

            # Get original compiled block
            # It is either a single statement or a list of statements (Compound)
            blk = node.body.block_items[0]
            if len(blk.block_items)==1:
                body = blk.block_items[0]
            else:
                body = blk.block_items

            # Get compiled replacement
            # It is either a single statement or a Compound
            blk = node.body.block_items[1]
            if len(blk.block_items)==1:
                repl = blk.block_items[0]
            else:
                repl = blk

            # Remove dummy function from ast
            placement.replace(c_ast.EmptyStatement())

            # Add compiled block to list of patches
            tplist.append((body, repl))
        
        if "tpatches" not in self.data:
            self.data["tpatches"] = {}    
        self.data["tpatches"][tag] = tplist

        # Apply tree patches before any AST manipulations are performed
        failed_patch = self._apply_tree_patches(self.data["tpatches"][tag], ast)
        if failed_patch is not None:
            raise Exception("Tree patch "+str(failed_patch)+" failed on "+tag)

        # Wrap single statement in compound statement
        transform.wrap_in_compound(ast)

        # Move assignments out of conditions
        transform.move_assignments_from_conditions(ast)

        # Move assignments out of assignments
        transform.move_assignments_from_assignments(ast)

        # Split chain assignments (takes care of a=b=c)
        # This is taken care of by move_assignments_from_assignments()
        # transform.split_chain_assignments(ast)

        # Combined assignments (+= and company) are handles at VA code output

        # Process enums
        self._process_enums(ast)

        
    def _apply_tree_patches(self, patches, ast):
        """
        Applies a list of tree *patches* to given *ast*. 

        A tree patch is a pair (old_ast, new_ast). 

        Return patch number that failed, None on success. 
        """
        for atpatch, (orig, new) in enumerate(patches):
            # Do it in reverse because otherwise all subsequent placements are invalidated by replace
            matches = [ p for p, _ in find_subblocks(ast, orig)]
            if len(matches)==0:
                return atpatch
            for p in reversed(matches):
                p.replace(new)
            
        return None
        
    def _process_enums(self, ast):
        """
        Collect enums in an AST. 
        Replace them with their respective integer values. 
        """
        # Translator enum -> integer
        xlat = {}
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Enum)
        ):
            if node.values is None:
                if self.debug>1:
                    print("  ignoring empty enum", node.name)
                continue
            # Start enumerating members with 0
            val = 0
            for e in node.values.enumerators:
                if e.value is not None:
                    # Use translator on this enum because values can refer to previously defined enums
                    val = evaluate.eval_expr(e.value, xlat)
                
                # Prepare translator - assign consecutive numbers to members of an enum
                # Enums are like identifiers corresponding to constants. 
                xlat[e.name] = val
                if self.debug>1:
                    print("  enum", e.name, "=", val)
                val += 1
            # Replace definition of an enum with an empty statement
            placement.replace(c_ast.EmptyStatement())
        
        # Replace all identifiers that correspond to an enum with concrete integer values. 
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.ID)
        ):
            if node.name in xlat:
                placement.replace(c_ast.Constant("int", str(xlat[node.name])))
