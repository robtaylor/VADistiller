from pycparser import c_ast, c_parser, c_generator

from .astlib import *
from .compiler import *
from . import evaluate

__all__ = [ 
    "split_chain_assignments", "fold_ifs", 
    "compact_compound", "compact", 
] 

#- Split chain assignments into a sequence of single assignments
def split_chain_assignments(ast):
    """
    Split chain assignments into single assignments. 

    a = b = c = d; -> { c=d; b=c; a=b; }
    """
    # If do-while, while, or for contain a body that is a single statement 
    # and that statement is a chain assignment, wrap it in a Compound. 
    for(node, placement, _) in Hierarchy(ast).matches(
        lambda node: (
            isinstance(node, c_ast.DoWhile) or 
            isinstance(node, c_ast.While) or 
            isinstance(node, c_ast.For)
        ) and 
        isinstance(node.stmt, c_ast.Assignment) and
        Hierarchy(node.stmt.rvalue).exists(
            lambda node: isinstance(node, c_ast.Assignment)
        )
    ): 
        # Replace stmt with Compound
        node.stmt = c_ast.Compound([node.stmt])

    # Whap if and else branches with a single statement that is 
    # a chain assignments into a Compound. 
    for(node, placement, _) in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.If)
    ):
        # if branch with a nested assignment
        if (
            isinstance(node.iftrue, c_ast.Assignment) and
            Hierarchy(node.iftrue.rvalue).exists(
                lambda node: isinstance(node, c_ast.Assignment)
            )
        ):
            node.iftrue = c_ast.Compound([node.iftrue])
        if (
            isinstance(node.iffalse, c_ast.Assignment) and
            Hierarchy(node.iffalse.rvalue).exists(
                lambda node: isinstance(node, c_ast.Assignment)
            )
        ):
            node.iffalse = c_ast.Compound([node.iffalse])
    
    # Expand nested assignments in compounds and cases
    # Each time shorted a chain by one link. 
    # Stop when we have one pass that does not change the code. 
    replaced = True
    while replaced:
        replaced = False
        # Find all compound statements
        for(node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Compound)
        ):
            # Scan block items
            result = []
            for s in node.block_items:
                # Not an assignment, append to resulting block and continue
                if not isinstance(s, c_ast.Assignment):
                    result.append(s)
                    continue
                # Assignment, extract node and placement of first subassignment
                n, p, _ = Hierarchy(s).first(
                    lambda node: isinstance(node, c_ast.Assignment)
                )
                # Found it, this is a chain (a = (b = c))
                if n:  
                    var = n.lvalue
                    # Append subassignment to resulting block (b = c)
                    result.append(n)
                    # Change a = (b = c) into a = b
                    p.replace(var)
                    replaced = True
                # Append (changed) assignment to resulting block
                result.append(s)
            node.block_items = result

        # Find all cases, do the same as with compounds
        for(node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Case)
        ):
            result = []
            for s in node.stmts:
                if not isinstance(s, c_ast.Assignment):
                    result.append(s)
                    continue
                n, p, _ = Hierarchy(s).first(
                    lambda node: isinstance(node, c_ast.Assignment)
                )
                if n:  
                    var = n.lvalue
                    result.append(n)
                    p.replace(var)
                    replaced = True
                result.append(s)
            node.stmts = result

# Fold ifs - remove branches that will never be reached
# use xlat and struct_vars to compute conditions
def fold_ifs(node, xlat, struct_vars):
    """
    Remove if branches that will never be reached. 

    *xlat* and *struct_vars* are passed to evaluate.eval_expr() 
    """
    change = True
    while change:
        change = False
        for n, p, _ in Hierarchy(node).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            c = evaluate.eval_expr(n.cond, xlat, struct_vars)
            # print(dump_c(n.cond), "=", c)
            if c is None:
                continue
            change = True
            if c:
                # Condition is true
                # Replace if with true branch
                p.replace(n.iftrue)
            elif not branch_empty(n.iffalse):
                # Condition is false and have false branch
                # Replace if with false branch
                p.replace(n.iffalse)
                n.cond = c_ast.UnaryOp("!", n.cond)
            else:
                # Condition is false and no false branch
                # Purge if
                p.replace(c_ast.EmptyStatement())

def compact_compound(ast):
    """
    Compact a compound statement by removing empty statements. 

    Return True if anything was removed. 
    """
    if isinstance(ast, c_ast.Compound):
        blk = [n for n in ast.block_items if not isinstance(n, c_ast.EmptyStatement)]
        if len(blk)<len(ast.block_items):
            ast.block_items = blk
            return True
    
    return False

def compact(ast):
    """.
    Compact *ast* by removing empty statements from ifs, whiles, and do-whiles. 
    Remove unnecessary nested compound statements. 
    Remove empty if and else branches, whiles, and do-whiles. 
    Remove whiles and do-whiles with a False condition. 
    """
    # If it is a compound compact it
    compact_compound(ast)

    # Find all subblocks
    change = True
    while change:
        change = False
        # Remove empty statements from compound statement
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Compound)
        ):
            change = change or compact_compound(node)

            # Merge compounds into parent compound
            blk = []
            for stmt in node.block_items:
                if isinstance(stmt, c_ast.Compound):
                    blk.extend(stmt.block_items)
                    change = True
                else:
                    blk.append(stmt)
            node.block_items = blk

        # Remove empty else branches
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.If) and 
            branch_empty(node.iffalse)
        ):
            node.iffalse = None
            # This is actually no change, it will just help clean up the ifs

        # Remove empty if branches with constant condition
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.If) and 
            branch_empty(node.iftrue)
        ):
            if not branch_empty(node.iffalse):
                # If empty, else not
                # Move else to if, invert condition
                node.iftrue = node.iffalse
                node.iffalse = None
                node.cond = c_ast.UnaryOp("!", node.cond)
                change = True
            else:
                # Both empty, check if condition is computable
                if evaluate.eval_expr(node.cond) is not None: 
                    # Remove if
                    placement.replace(c_ast.EmptyStatement())
                    change = True

        # Remove while loops where condition is always False
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.While)
        ):
            c = evaluate.eval_expr(node.cond) 
            if c is not None and not c:
                # False condition, remove while
                placement.replace(c_ast.EmptyStatement())
                change = True
            elif c is not None and branch_empty(node.stmt):
                # Empty while, constant condition, remove while
                placement.replace(c_ast.EmptyStatement())
                change = True

        # Remove do while loops where condition is always False
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.DoWhile)
        ):
            c = evaluate.eval_expr(node.cond) 
            if c is not None and branch_empty(node.stmt):
                # Empty do-while, constant condition, remove do-while
                placement.replace(c_ast.EmptyStatement())
                change = True
