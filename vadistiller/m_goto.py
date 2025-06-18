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
    
    # Do not use - may wrap labels into an if/else branch
    # which makes the goto transformation impossible. 
    def _if_goto_tail_wrap(self, ast):
        """
        Transform 
            { ... if (cond) goto label; ... }
        into 
            { ... if (cond) goto label; else { ... } }
        """
        # Ifs that were processed
        flagged = set()
        done = False
        
        # Handle all ifs that match the pattern
        while not done:
            # Look for compounds
            for n, p, _ in Hierarchy(ast).matches(
                lambda node: isinstance(node, c_ast.Compound)
            ):
                # First unprocessed if that matches the pattern
                n1, p1, _ = Hierarchy(n).first(
                    lambda node: isinstance(node, c_ast.If) and 
                        node not in flagged and (
                        isinstance(node.iftrue, c_ast.Goto) or
                        (
                            isinstance(node.iftrue, c_ast.Compound) and
                            len(node.iftrue.block_items)>0 and 
                            isinstance(node.iftrue.block_items[0], c_ast.Goto)
                        ) 
                    )
                )

                # No such if
                if n1 is None:
                    done = True
                    break
                
                # Collect tail statements
                if isinstance(p1.parent, c_ast.Compound):
                    flagged.add(n1)
                    tail = p1.parent.block_items[p1.ndx+1:]
                    if len(tail)>0:
                        # Wrap in else
                        p1.parent.block_items = p1.parent.block_items[:p1.ndx+1]
                        n1.iffalse = c_ast.Compound(tail)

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
        
    def _transform_gotos(self, ast, cname):
        """
        Transform gotos into ifs. Creates constants in *cname* namespace. 
        """
        # with open("before.txt", "w") as f:
        #     f.write(compiler.dump_c(ast))
        
        # Look for gotos, register destination labels that are targeted by gotos
        label_vars = {}
        ndx = 0
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Goto)
        ):
            name = n.name
            if name not in label_vars:
                key = self._c_add(cname, name, { "type": "int", "init": str(ndx) }, with_index=True)
                label_var = self._va_add(cname, key)
                label_vars[name] = label_var
                ndx += 1

        # Find last label
        last_label = None
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label) and
            node.name in label_vars
        ):
            last_label = n.name

        # Register destination variable if there are targeted labels
        if len(label_vars)>0:
            key = self._c_add(cname, "goto_destination", { "type": "int", "init": "-1" }, with_index=True)
            goto_destination = self._va_add(cname, key)

        # For each goto go up hierarchy, split trailing blocks and wrap obtained fragments. 
        # If a statement is a wrapped block, skip it. 
        # Fragment starting with last label is not wrapped if it is the last fragment in a block. 
        # Do it iteratively, one goto at a time
        
        # Wrapped blocks
        # Key is block, value is a set of enclosed labels
        wrapped_blocks = {}

        while True:
            # Find first goto
            n, p, h = Hierarchy(ast).first(
                lambda node: isinstance(node, c_ast.Goto)
            )

            # No more gotos, done
            if n is None:
                break

            # Get label
            goto_label = n.name

            # Go up hierarchy from that goto, 
            # stop when a block with destination label is reached
            for pl in reversed(h):
                parent = pl.parent
                ndx = pl.ndx

                # Ignore parents that are not compounds
                if not isinstance(parent, c_ast.Compound):
                    continue
                
                # Ignore empty blocks
                if len(parent.block_items)==0:
                    continue

                # Ignore blocks with no trailing statements
                if len(parent.block_items)==ndx+1:
                    continue

                # Go through trailing statements, collect fragments
                # Split at labels. Wrapped blocks are treated as fragments. 
                # Fragments contains lists of statements or statements (for wrapped blocks)
                fragments = []
                fragment = []
                finished = False
                for stmt in parent.block_items[ndx+1:]:
                    if stmt in wrapped_blocks:
                        # Trailing statement is a wrapped block
                        if len(fragment)>0:
                            fragments.append(fragment)
                            fragment = []
                        fragments.append(stmt)
                    elif isinstance(stmt, c_ast.Label) and stmt.name in label_vars:
                        # Found a label that is targeted by a goto  
                        if len(fragment)>0:
                            fragments.append(fragment)
                        # Start new fragment at label
                        fragment = [stmt]
                    else:
                        # Ordinary statement
                        fragment.append(stmt)

                if len(fragment)>0:
                    fragments.append(fragment)

                # Wrap fragments that are not already wrapped
                wrapped = []
                trailing = []
                for ii, fragment in enumerate(fragments):
                    if isinstance(fragment, list):
                        # Not wrapped yet, create a compound
                        f_comp = c_ast.Compound(fragment)
                        enclosed_labels = set()
                        # Go down the fragment, look for labels
                        for lnode, _, _ in Hierarchy(f_comp).matches(
                            lambda node: isinstance(node, c_ast.Label) and
                            node.name in label_vars
                        ):
                            enclosed_labels.add(lnode.name)
                        # Create condition
                        cond = c_ast.BinaryOp("<", c_ast.ID(goto_destination), c_ast.Constant("int", "0"))
                        for l in enclosed_labels:
                            cond = c_ast.BinaryOp("||", cond, c_ast.BinaryOp(
                                "==", 
                                c_ast.ID(goto_destination), 
                                c_ast.ID(label_vars[l])
                                )
                            )
                        
                        # If last fragment is unwrapped (a list) and 
                        # the first statement is the last label, do not wrap
                        if (
                            ii==len(fragments)-1 and 
                            isinstance(fragment, list) and
                            len(fragment)>0 and 
                            isinstance(fragment[0], c_ast.Label) and
                            fragment[0].name==last_label
                        ):
                            # Do not wrap, treat as wrapped fragment 
                            trailing = fragment
                        else:
                            # Wrap
                            wb = c_ast.If(cond, f_comp, None)
                            wrapped.append(wb)
                            wrapped_blocks[wb] = enclosed_labels
                            finished = True
                    else:
                        # Already wrapped, just add it
                        wrapped.append(fragment)
                        if fragment not in wrapped_blocks:
                            raise Exception("Already wrapped fragment should be in the list.")
                        
                        enclosed_labels = wrapped_blocks[fragment]

                    # If enclosed labels contains destination, we are done
                    if goto_label in enclosed_labels:
                        finished = True

                # Done wrapping, reconstruct parent
                parent.block_items = parent.block_items[:ndx+1]+wrapped+trailing

                # If last label was reached, we are done wrapping
                if finished:
                    break
            
            # Replace goto
            p.replace(
                c_ast.Assignment(
                    "=", c_ast.ID(goto_destination), 
                    c_ast.ID(label_vars[goto_label])
                )
            )
        
        # Insert goto_destination = -1 at all labels
        for n, p, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label) and
            node.name in label_vars
        ):
            n.stmt = c_ast.Compound([
                c_ast.Assignment("=", c_ast.ID(goto_destination), c_ast.Constant("ini", "-1")), 
                n.stmt
            ])

        # with open("after.txt", "w") as f:
        #     f.write(compiler.dump_c(ast))
    
        


    