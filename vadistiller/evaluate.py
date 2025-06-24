# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast

from .astlib import Hierarchy

__all__ = [ "eval_const", "eval_expr", "simplify_zero", "simplify_one", "remove_pm_seq", "remove_inv_seq" ]


# Evaluate a constant
def eval_const(node):
    """
    Evaluate a constant AST node. Return its value. 

    Return None on failure. 
    """
    if not isinstance(node, c_ast.Constant):
        # Not a constant node
        return None
    
    if node.type == "int":
        # Integer
        txt = node.value
        if node.value.startswith("0x"):
            # Hex
            return int(txt[2:], 16)
        else:
            # Decimal
            return int(txt)
    if node.type == "long int":
        # Long integer
        # Remove trailing 'l'
        txt = node.value[:-1]
        if node.value.startswith("0x"):
            # Hex
            return int(txt[2:], 16)
        else:
            # Decimal
            return int(txt)
    elif node.type in [ "float", "double" ]:
        # Float and double
        return float(node.value)
    elif node.type == "string":
        # String, remove quotes
        return node.value[1:-1]
    else:
        # Don't know how to handle that
        return None

def eval_expr(node, xlat={}, struct_vars=None):
    """
    Evaluate expression given by *node*. 

    If a node type is not listed here the expression using that node 
    type is undecided. If any subexpression is undecided the expression 
    is undecided. 
    
    If *struct_vars* dictionary is given the variable name from struct 
    reference is translated into a tag using *struct_vars*. variable 
    name is not found in *struct_vars* the expression is undecided. 
    If *struct_vars* is not given the variable name is used as the tag. 
    The (tag, struct member name) pair is translated into a value 
    with the *xlat* dictionary. If the pair is not found is *xlat* the 
    expression is undecided. 

    Identifiers (variables) are translated using *xlat*. First a key 
    of the form (None, variable name) is checked. If it is present the 
    value is pulled from *xlat*. If not, variable name is tried as the 
    key. If key is present it is used to retrieve the variable value. 
    If key is not found the expression is undecided. 

    Return None if the expression is undecided. 
    """

    value = 0
    if isinstance(node, c_ast.Constant):
        # Constant, evaluate it
        return eval_const(node)
    elif isinstance(node, c_ast.BinaryOp):
        # Binary operator, evaluate left and right operand
        l = eval_expr(node.left, xlat, struct_vars)
        r = eval_expr(node.right, xlat, struct_vars)
        # Check zero multiplication
        if node.op=="*":
            if (
                (l is not None and l==0) or
                (r is not None and r==0)
            ):
                return 0
        # Both nodes failed to be evaluated
        if l is None and r is None:
            # Insufficient information, undecided
            return None
        # Short circuit ops
        if node.op=="&&":
            # Logical and
            if l is not None and r is not None:
                # Both operands evaluated to a value, compute
                return l and r
            elif ((l is not None and not l) or (r is not None and not r)):
                # One of the operands evaluated and is False
                # Enough information to decide the result is False
                return False
            else:
                # Insufficient information, undecided
                return None
        elif node.op=="||":
            # Logical or
            if l is not None and r is not None:
                # Both operands evaluated to a value, compute
                return l or r
            if ((l is not None and l) or (r is not None and r)):
                # One of the operands evaluated and is True
                # Enough information to decide the result is True
                return True
            else:
                # Insufficient information, undecided
                return None
        # Other ops
        if l is None or r is None:
            # If not both operands are known, the result is undecided
            return None
        if node.op=="|":
            return l | r
        elif node.op=="&":
            return l & r
        elif node.op=="^":
            return l ^ r
        elif node.op=="<<":
            return l << r
        elif node.op==">>":
            return l >> r
        elif node.op=="==":
            return l == r
        elif node.op=="!=":
            return l != r
        elif node.op==">":
            return l > r
        elif node.op=="<":
            return l < r
        elif node.op==">=":
            return l >= r
        elif node.op=="<=":
            return l <= r
        elif node.op=="+":
            return l + r
        elif node.op=="-":
            return l - r
        elif node.op=="*":
            return l * r
        else:
            # Don't know how to handle that op
            return None
    elif isinstance(node, c_ast.UnaryOp):
        # Unary operators, evaluate operand
        e = eval_expr(node.expr, xlat, struct_vars)
        if e is None:
            # Cannot evaluate operand, undecided
            return None
        elif node.op=="!":
            return not e
        elif node.op=="~":
            return ~int(e)
        elif node.op=="-":
            return -e
        elif node.op=="+":
            return e
        else:
            # Don't know how to handle that op
            return None
    elif isinstance(node, c_ast.StructRef) and isinstance(node.name, c_ast.ID) :
        # Struct member reference
        if struct_vars is not None:
            # We have struct_vars. Use it to translate struct variable name into a tag. 
            # Is there a node.name.name (struct variable name) in struct_vars
            if node.name.name not in struct_vars:
                # Not there, cannot translate it. Expression is undecided. 
                return None
            # Translate node.name.name into a struct variable tag. 
            sv = struct_vars[node.name.name]
        else:
            # No struct_vars. Use node.name.name as tag. 
            sv = node.name.name
        # Is there a (tag, node.field.name) entry in xlat? 
        if (sv, node.field.name) not in xlat:
            # No, expression is undecided. 
            return None
        # Translate struct member reference into a value. 
        return xlat[(sv, node.field.name)]
    elif isinstance(node, c_ast.ID):
        # Identifier
        if (None, node.name) in xlat:
            # There is a (None, node.name) entry in xlat. 
            # Use it to translate name into a value. 
            return xlat[(None, node.name)]
        elif node.name in xlat:
            # There is a node.name entry in xlat. 
            # Use it to translate name into a value. 
            return xlat[node.name]
        else:
            # Identifier is not in xlat, don't know its value. 
            # The expression is undecided. 
            return None
        
    else:
        # Unknown node type. The expression is undecided. 
        return None

# Simplify +,- with 0
def simplify_zero(ast):
    """
    Simplify arithmetic operations with zeros.  
    """
    # Repeat until nothing changes
    change = True
    while change:
        change = False

        # All calls to eval_expr() are preformed without values for 
        # identifiers and struct field references. They can handle 
        # only constants. 

        # 0 + x -> x
        # x + 0 -> x
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "+"
        ):
            e = eval_expr(node.left)
            if e is not None and e==0:
                placement.replace(node.right)
                change = True
                continue
            
            e = eval_expr(node.right)
            if e is not None and e==0:
                placement.replace(node.left)
                change = True
                continue
        
        # 0 - x -> -x
        # x - 0 -> x
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "-"
        ):
            e = eval_expr(node.left)
            if e is not None and e==0:
                placement.replace(c_ast.UnaryOp("-", node.right))
                change = True
                continue
            
            e = eval_expr(node.right)
            if e is not None and e==0:
                placement.replace(node.left)
                change = True
                continue
        
        # +0 -> 0
        # -0 -> 0
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.UnaryOp) and 
            (node.op == "+" or node.op == "-") and 
            isinstance(node.expr, c_ast.Constant) and 
            node.expr.type == "int" and
            node.expr.value == "0"
        ):
            placement.replace(node.expr)
            change = True
            continue

        # 0*x -> 0
        # x*0 -> 0
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "*" and 
            isinstance(node.left, c_ast.Constant) and 
            node.left.type == "int" and
            node.left.value == "0"
        ):
            placement.replace(node.left)
            change = True
            continue

        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "*" and 
            isinstance(node.right, c_ast.Constant) and 
            node.right.type == "int" and
            node.right.value == "0"
        ):
            placement.replace(node.right)
            change = True
            continue

# Simplify *,/ with 1
def simplify_one(ast):
    """
    Simplify arithmetic operations with ones.  
    """
    # Repeat until nothing changes
    change = True
    while change:
        change = False

        # All calls to eval_expr() are preformed without values for 
        # identifiers and struct field references. They can handle 
        # only constants. 

        # 1 * x -> x
        # x * 1 -> x
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "*"
        ):
            e = eval_expr(node.left)
            if e is not None and e==1:
                placement.replace(node.right)
                change = True
                continue
            
            e = eval_expr(node.right)
            if e is not None and e==1:
                placement.replace(node.left)
                change = True
                continue
        
        # x / 1 -> x
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.BinaryOp) and 
            node.op == "/"
        ):
            e = eval_expr(node.right)
            if e is not None and e==1:
                placement.replace(node.left)
                change = True
                continue

def remove_pm_seq(ast):
    """
    Join sequences of +/- unary operations into one.  
    """
    # Wrap AST in a compound statement
    tmp = c_ast.Compound([ast])
    # Look for unary + and -
    for node, placement, _ in Hierarchy(tmp).matches(
        lambda node: isinstance(node, c_ast.UnaryOp) and
        node.op in [ "+", "-" ]
    ):
        # Assume expression has + sign
        sgn = 1
        # Get unary op node
        expr = node
        # Repeatedly remove unary +/- and correct sign of expression
        while isinstance(expr, c_ast.UnaryOp) and expr.op in [ "+", "-" ]:
            sgn = sgn if expr.op=="+" else -sgn
            expr = expr.expr
        # Replace expr with -expr if final sign is negative
        if sgn==1:
            placement.replace(expr)
        else:
            placement.replace(c_ast.UnaryOp("-", expr))
    
    return tmp.block_items[0]

def remove_inv_seq(ast):
    """
    Remove sequence of logical negations.  
    """
    # Wrap AST in a compound statement
    tmp = c_ast.Compound([ast])
    while True:
        # Look for !!
        for node, placement, _ in Hierarchy(tmp).matches(
            lambda node: isinstance(node, c_ast.UnaryOp) and
            node.op=="!" and
            isinstance(node.expr, c_ast.UnaryOp) and 
            node.expr.op=="!"
        ):
            placement.replace(node.expr.expr)
        else:
            break
    
    return tmp.block_items[0]
