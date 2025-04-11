# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import copy
from pycparser import c_ast
from pprint import pprint

from . import astlib, transform, compiler, evaluate
from .astlib import Hierarchy, Placement


class GotoMixin:
    def has_goto(self, ast):
        """
        Sanity check if all gotos are eliminated. 

        Returns True if there is at least one goto left. 
        """
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Goto)
        ):
            return True
        
        return False

    def _remove_labels(self, ast):
        """
        Remove all labels from code.  
        """
        # Remove labels
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label)
        ):
            placement.replace(node.stmt)

    # Just for MOS2
    def _if_tail_merge(self, placement):
        """
        Merge statements tailing the if/else-if/else block given by
        *placement* with individual block, and remove the tail statements. 

        Assumes all blocks are compounds. 
        """
        # Get parent, should be a compound
        parent_blk = placement.parent
        if not isinstance(parent_blk, c_ast.Compound):
            return
        
        # Index of if within parent, get stuff after if, remove it from parent
        stmts_after = parent_blk.block_items[placement.ndx+1:]
        parent_blk.block_items = parent_blk.block_items[:placement.ndx+1]
        
        # Merge collected statements into the if chain blocks
        atnode = placement.node()
        while True:
            # We may be at an if or an ordinary block
            if isinstance(atnode, c_ast.If):
                work_on = atnode.iftrue
            else:
                work_on = atnode
            
            # Add to block tail
            if isinstance(work_on, c_ast.Compound):
                work_on.block_items = work_on.block_items + stmts_after
            
            # Proceed            
            if isinstance(atnode, c_ast.If):
                atnode = atnode.iffalse
            else:
                break
        
    def _merge_if_goto(self, ast, label):
        """
        Merge sequential ifs that invoke a goto to the given label. 
        """
        while True:
            changed = False
            for n, p, _ in astlib.Hierarchy(ast).matches(
                lambda node: isinstance(node, c_ast.If) and 
                isinstance(node.iftrue, c_ast.Goto) and 
                node.iftrue.name == label and
                node.iffalse is None
            ):
                if not isinstance(p.parent, c_ast.Compound):
                    continue
                
                # Look for subsequent statements
                conds = []
                for stmt in p.parent.block_items[p.ndx:]:
                    if (
                        isinstance(stmt, c_ast.If) and 
                        isinstance(stmt.iftrue, c_ast.Goto) and 
                        stmt.iftrue.name == label and
                        stmt.iffalse is None
                    ):
                        conds.append(stmt.cond)
                    else:
                        break
                
                # Just one if
                if len(conds)<2:
                    continue

                # Merge conditions
                cond = conds[0]
                for c in conds[1:]:
                    cond = c_ast.BinaryOp("||", cond, c)
                
                # Replace first if's condition
                p.parent.block_items[p.ndx].cond = cond

                # Remove remaining ifs
                for ndx in range(p.ndx+1, p.ndx+len(conds)):
                    p.parent.block_items[ndx] = c_ast.EmptyStatement()
                
                changed = True
                break
            
            if not changed:
                break

    def _goto_if_tail_block_transform(self, ast, label):
        """
        Find all conditional gotos that jump to a label. 
        Negate the condition, put goto in else branch and 
        everything that follows after the original if into 
        the if branch. 
        """
        while True:
            changed = False
            for n, p, _ in astlib.Hierarchy(ast).matches(
                lambda node: isinstance(node, c_ast.If) and 
                isinstance(node.iftrue, c_ast.Goto) and 
                node.iftrue.name == label and
                node.iffalse is None
            ):
                if not isinstance(p.parent, c_ast.Compound):
                    continue
                
                # Remove tail
                tail = p.parent.block_items[p.ndx+1:]
                p.parent.block_items = p.parent.block_items[:p.ndx+1]

                # Negate condition
                n.cond = c_ast.UnaryOp("!", n.cond)

                # Move goto to else, tail to if
                n.iffalse = n.iftrue
                n.iftrue = c_ast.Compound(tail)

                changed = True
                break

            if not changed:
                break

    def _get_labelled_if_block_statements(self, ast, label) :
        """
        Find a labelled if block. Return list of stetements 
        from that block without the label. Assumes label is 
        the first statement. 

        Returns None if no such block is found. 
        """
        for n, p, _ in astlib.Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            if (
                isinstance(n.iftrue, c_ast.Compound) and 
                isinstance(n.iftrue.block_items[0], c_ast.Label) and
                n.iftrue.block_items[0].name == label
            ):
                stmts = n.iftrue.block_items[:]
                stmts[0] = stmts[0].stmt
                return stmts
            
            if (
                isinstance(n.iffalse, c_ast.Compound) and 
                isinstance(n.iffalse.block_items[0], c_ast.Label) and
                n.iffalse.block_items[0].name == label
            ):
                stmts = n.iffalse.block_items[:]
                stmts[0] = stmts[0].stmt
                return stmts

        return None
          
    def _check_label_reachability(self, ast):
        """
        For all gotos check if the corresponding labels are later on 
        within the same block or later on within a parent block.  
        Labels under an if within a parent block are not reachable 
        and require manual manipulation of the code. 
        """
        for n, p, h in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Goto)
        ):
            label = n.name

            # Look for label in block below
            found = False
            for pl in reversed(h):
                node = pl.parent
                ndx = pl.ndx
                if isinstance(node, c_ast.Compound):
                    # Scan from ndx+1 to end
                    for stmt in node.block_items[ndx+1:]:
                        if (
                            isinstance(stmt, c_ast.Label) and
                            stmt.name == label
                        ):
                            # Found it
                            found = True
                            break
                if found:
                    break

            if not found:
                print(compiler.dump_c(p.parent))
                raise Exception("Label is not reachable in a simple way.")
        
    def _transform_gotos(self, ast):
        """
        Transform gotos into ifs.
        """
        # Look for gotos, register destination labels
        labels = {}
        ndx = 0
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Goto)
        ):
            name = n.name
            if name not in labels:
                labels[name] = ndx
                ndx += 1

        # Remove all unregistered labels
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label)
        ):
            if n.name not in labels:
                p.replace(n.stmt)

        # For each goto
        # Go up the history and wrap all subsequent statements in a block in ifs
        # If condition for now is goto_destination<0 (no goto). 
        # Remember all inserted ifs. 

        # Set of processed gotos
        processed_gotos = set()

        # Set of processed blocks
        processed_blocks = set()
        while True:
            # Get first unprocessed goto
            n, p, h = Hierarchy(ast).first(
                lambda node: isinstance(node, c_ast.Goto) and 
                n not in processed_gotos
            )

            # No more gotos, done
            if n is None:
                break

            # Mark goto as processed
            processed_gotos.add(n)
            
            # Wrap blocks after goto
            for pl in reversed(h):
                parent = pl.parent
                ndx = pl.ndx

                # Ignore parents that are not compounds
                if not isinstance(parent, c_ast.Compound):
                    continue
                
                # Empty block, continue
                if len(parent.block_items)==0:
                    continue

                # No trailing statements, continue
                if len(parent.block_items)==ndx+1:
                    continue

                # If first statement is a wrapped block, we are done
                if parent.block_items[ndx+1] in processed_blocks:
                    break
                
                # Split subsequent statements into blocks, where all blocks
                # but the first one must start with a label
                blks = []
                blk = []
                first = True
                for stmt in parent.block_items[ndx+1:]:
                    # New block, append to list of blocks if it is not empty
                    if isinstance(stmt, c_ast.Label) and len(blk)>0:
                        blks.append(blk)
                        blk = []
                    
                    first = False
                    blk.append(stmt)
                if len(blk)>0:
                    blks.append(blk)

                if len(blks)==0:
                    continue
                
                # Wrap each block into an if
                wrapped = [ 
                    c_ast.If(
                        c_ast.BinaryOp("<", c_ast.ID("goto_destination"), c_ast.Constant("int", "0")), 
                        c_ast.Compound(blk), None
                    ) for blk in blks 
                ]

                # Add to processed blocks
                for w in wrapped:
                    processed_blocks.add(w)
                
                # Replace trailing statements with wrapped blocks
                parent.block_items = parent.block_items[:ndx+1]+wrapped

        # Go through wrapped blocks, collect all labels, update condition
        for blk in processed_blocks:
            wrapped_labels = set()
            for n, p, h in Hierarchy(blk).matches(
                lambda node: isinstance(node, c_ast.Label)
            ):
                wrapped_labels.add(n.name)

            # Update condition
            cond = blk.cond
            for l in wrapped_labels:
                label_ndx = labels[l]
                cond = c_ast.BinaryOp("||", cond, c_ast.BinaryOp(
                    "==", 
                    c_ast.ID("goto_destination"), 
                    c_ast.Constant("int", str(label_ndx))
                )
            )
            blk.cond = cond

        print(compiler.dump_c(ast))
        1/0

        # Replace goto with destination variable assignment

        # Register destination variable


    