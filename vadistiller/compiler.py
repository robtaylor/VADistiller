# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast, c_parser, c_generator
from . import astlib

__all__ = [ "ccfile", "ccex", "ccblk", "dump_c" ]


def ccfile(sources, filename="<none>"):
    """
    Compile *sources*, return AST.  

    The name of the file can optionally be given via *filename*. 
    """
    parser = c_parser.CParser()
    return parser.parse(sources, filename=filename)

def ccex(expr, prologue=""):
    """
    Compile expression *expr* into AST. 

    The code is wrapped into a mock main() function. 
    *prologue* is added before the main() function. 

    Returns an AST. 
    """
    s = prologue+"\n"+"int main() { __expr__ = ("+expr+"); }"
    parser = c_parser.CParser()
    ast = parser.parse(s, filename='<none>')
    # Find main() definition
    main = astlib.func_def(ast, "main")
    # Get body, extract rvalue from first statement
    if (
        main is not None and
        len(main.body.block_items)==1 and
        isinstance(main.body.block_items[0], c_ast.Assignment)
    ): 
        return main.body.block_items[0].rvalue
    else:
        return None
    
def ccblk(blk, prologue=""):
    """
    Compile a block of statements into an AST. 

    The code is wrapped into a mock main() function. 
    *prologue* is added before the main() function. 

    a; -> single node
    a; b; c; ->  list of nodes
    { a; b; c; } -> single node (Compound)
    """
    s = prologue+"\n"+"int main() { "+blk+" }"
    parser = c_parser.CParser()
    ast = parser.parse(s, filename='<none>')
    # Find main definition
    main = astlib.func_def(ast, "main")
    if main is not None: 
        if len(main.body.block_items)==1:
            return main.body.block_items[0]
        else:
            return main.body.block_items
    else:
        return None

def dump_c(ast, indent=0):
    """ 
    Convert AST to C code. Return a string. 
    Indents code by *indent* spaces. 
    """
    cdumper = c_generator.CGenerator()
    cdumper.indent_level = indent
    return cdumper.visit(ast)
