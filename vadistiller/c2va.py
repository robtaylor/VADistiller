# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast

from .astlib import NodeVisitor, Placement
from .transform import indent_text
from . import astlib, evaluate
from .compiler import dump_c

class VADump(NodeVisitor):
    """
    Dumps C AST in Verilog-A. Callable object that forwards 
    all arguments to NodeVisitor.__call__(). 
    
    Returns Verilog-A string. 

    Constructor arguments:
    * *cvt*    .. VADistiller object
    * *indent* .. initial indentation
    """
    # Verilog-A operator precedence 
    # Only C operators with equivalents in Verilog-A are listed
    # Lower number, lower precedence
    # Unary operators have highest precedence (100)
    precedence_map = {
        '*': 10, '/': 10, '%': 10, 
        '+': 9, '-': 9, 
        '<<':8, '>>': 8, 
        '<': 7, '<=': 7, '>': 7, '>=': 7, 
        '==': 6, '!=': 6, 
        '&': 5, 
        '^': 4, 
        '|': 3, 
        '&&': 2, 
        '||': 1
    }
    
    # Special functions that are handled differently
    special_funcs= [
        "VA_LITERAL_OUTPUT", 
        "VA_INLINE_OUTPUT", 
        "VA_ROW_COMMENT", 
    ]

    # C to Verilog-A function name translation
    fn_xlat = {
        "log": "ln", 
        "log10": "log", 
        "fabs": "abs", 
    }

    def __init__(self, cvt, indent=0):
        self.cvt = cvt
        self.indent = indent
        self.ind = 0
        self.stack = []
        self._strict = True

    def set_indent(self, indent):
        self.indent = indent

    def _unindent_if_chain(self, fmt, unindent=0):
        """
        Removes *unindent* indentations from a formatted if statement. 
        Removes all indentations from first line. 

        Used for formatting if-else-if chains. 
        """
        first = True
        lines=[]
        for l in fmt.split("\n"):
            if first:
                first=False
                l = l.lstrip()
            elif len(l)>=unindent and l[:unindent]==" "*unindent:
                l = l[unindent:]
            lines.append(l)
        
        return "\n".join(lines)
        
    def _is_exprlist(self, node):
        """
        If expression list is encountered, panics. 
        """
        if isinstance(node, c_ast.ExprList):
            print(dump_c(node))
            raise Exception(str(node.coord)+" : expression lists are not allowed")

    def _is_expr(self, node):
        """
        Return True of *node* is an expression. 

        At this point all struct member references must be translated. 
        """
        return (
            isinstance(node, c_ast.UnaryOp) or
            isinstance(node, c_ast.BinaryOp) or
            isinstance(node, c_ast.Assignment) or
            isinstance(node, c_ast.ID) or 
            (
                isinstance(node, c_ast.FuncCall) and 
                not (
                    isinstance(node.name, c_ast.ID) and 
                    node.name.name in self.special_funcs
                )   
            )
        )

    def _make_statement(self, node, fmt):
        """
        Input string is *fmt*. It must be generated from C AST *node*. 

        If *node* is an identifier and it is listed in config["output_va_fragments"] 
        returns corresponding Verilog-A code from the dictionary. 

        If *node* is not an identifier indents statements formatted in *fmt*. 
        Does not indent expressions (returns unindented *fmt*). 
        """
        # Is expression an identifier that should be replaced
        if (
            isinstance(node, c_ast.ID) and
            node.name in self.cvt.cfg["output_va_fragments"]
        ):  
            frag = self.cvt.cfg["output_va_fragments"][node.name]
            frag = self.cvt._translate_to_ns(frag)
            
            if len(frag)>0:
                return indent_text(self.ind, frag)
            else:
                return ""
        
        # Indent expressions
        if self._is_expr(node):
            txt = (" "*self.ind) + fmt + ";"
        else:
            txt = fmt

        return txt

    def _check_case(self, node):
        """
        Check if case/default has a break at the end and no break in the middle. 
        """
        if node.stmts is None or len(node.stmts)==0:
            return True
        
        if not isinstance(node.stmts[-1], c_ast.Break):
            print(dump_c(node))
            raise Exception(str(node.coord)+" : Case does not end with a break.")

        for stmt in node.stmts[:-1]:
            if isinstance(stmt, c_ast.Break):
                print(dump_c(node))
                raise Exception(str(node.coord)+" : Case has a break in the middle.")

        return True

    def visit_ID(self, node, placement):
        """
        Handle identifiers. Pushes identifier name to stack. 

        Pushes identifier name on stack. 
        """
        # No children
        self.stack.append(node.name)

    def visit_Constant(self, node, placement):
        """
        Handle constants. Pushes formatted constant on stack. 
        Changes 
        * .5 to 0.5. 
        * .e to .0e
        """
        if node.type == "double" and node.value[0]==".":
            self.stack.append("0"+node.value)
        elif node.type == "double" and ".e" in node.value:
            self.stack.append(node.value.replace(".e", ".0e"))
        else:
            self.stack.append(node.value)

    def visit_UnaryOp(self, node, placement):
        """
        Handles unary operators. Pushes formatted string on stack. 
        
        Visits children first. Formatted children are placed on stack. 

        Panics on expression lists. 

        If formatted expression is a binary operation it is
        parenthesized. 
        """
        self.visit_children(node, placement)

        self._is_exprlist(node.expr)
        
        expr = self.stack.pop()
        if isinstance(node.expr, c_ast.BinaryOp):
            expr = "(" + expr +")"
        
        # Unary operators have highest precedence in Verilog-A
        # No need for parenthesis
        self.stack.append(node.op + expr)

    def visit_BinaryOp(self, node, placement):
        """
        Handles binary operators. Pushes formatted string on stack. 
        
        Visits children first. Formatted children are placed on stack. 

        Panics on expression lists. 

        If formatted child is a binary operation with lower precedence 
        it is parenthesized. Because associativity is left for all 
        operators applies parenthesis on right binary operation child 
        even if it has the same precedence. 
        """
        self.visit_children(node, placement)

        self._is_exprlist(node.left)
        self._is_exprlist(node.right)

        rexpr = self.stack.pop()
        lexpr = self.stack.pop()

        # Left operator has
        # - lower precedence - needs parentehsis
        if (
            isinstance(node.left, c_ast.BinaryOp) and
            self.precedence_map[node.left.op] < self.precedence_map[node.op]
        ):
            lexpr = "("+lexpr+")"

        # Right operator has 
        # - same precedence - needs parenthesis, associativity is left for all operators
        # - lower precedence - needs parenthesis
        if (
            isinstance(node.right, c_ast.BinaryOp) and
            self.precedence_map[node.right.op] <= self.precedence_map[node.op]
        ):
            rexpr = "("+rexpr+")"

        self.stack.append(lexpr + node.op + rexpr)

    def visit_TernaryOp(self, node, placement):
        """
        Handles ternary operator. Pushes formatted string on stack. 
        
        Visits children first. Formatted children are placed on stack. 

        Panics on expression lists. 

        Parenthesizes all children. 
        """
        # Has lowest precedence
        self.visit_children(node, placement)

        self._is_exprlist(node.cond)
        self._is_exprlist(node.iftrue)
        self._is_exprlist(node.iffalse)

        iffalse = self.stack.pop()
        iftrue = self.stack.pop()
        cond = self.stack.pop()

        self.stack.append("((" + cond +") ? (" + iftrue + ") : (" + iffalse + "))")

    def visit_Assignment(self, node, placement):
        """
        Handles assignment. Pushes formatted string on stack. 

        Visits children first. Formatted children are placed on stack. 

        Panics on expression lists. 

        Converts update operators (e.g. a+=b) with ordinary ones (e.g. a=a+b). 
        """
        self.visit_children(node, placement)

        self._is_exprlist(node.lvalue)
        self._is_exprlist(node.rvalue)

        rvalue = self.stack.pop()
        lvalue = self.stack.pop()

        if node.op in [ "+=", "-=", "*=", "/=" ]:
            self.stack.append(lvalue + " = " + lvalue + " " + node.op[0] + " (" + rvalue + ")")
        else:    
            self.stack.append(lvalue + " " + node.op + " " + rvalue)

    def visit_EmptyStatement(self, node, placement):
        """
        Handles empty statement. Pushes formatted statement on stack. 
        """
        self.stack.append((" "*self.ind) + ";")

    def visit_Compound(self, node, placement):
        """
        Handles compound statements. Pushes formatted statement on stack. 

        Visits children first. Formatted children are placed on stack. 
        """
        self.visit_children(node, placement)
        
        lst = []
        for _ in range(len(node.block_items)):
            lst.append(self.stack.pop())

        txt = ""
        if node.block_items is not None:
            first = True
            for n, s in zip(node.block_items, reversed(lst)):
                # Empty defaults are ignored (inside switch stmt which is a Compound)
                if (
                    isinstance(n, c_ast.Default) and (
                        n.stmts is None or
                        ( len(n.stmts)>0 and isinstance(n.stmts[0], c_ast.Break) )
                    )
                ):
                    # Empty default, ignore
                    continue

                stxt = self._make_statement(n, s)
                if len(stxt)>0:
                    if first:
                        first = False
                    else:
                        txt += "\n"
                # Indent expressions, add semicolon
                txt += stxt
            
        self.stack.append(txt)

    def visit_Label(self, node, placement):
        """
        Handles labels. Pushes formatted statement on stack. 
        
        Labeled expressions are promoted to statements. 
        """
        self.visit_children(node, placement)

        # Ignore label, promote expression to statement
        txt = self.stack.pop()
        txt = self._make_statement(node.stmt, txt)
        self.stack.append(txt)
        
    def visit_If(self, node, placement):
        """
        Handles if statement. Pushes formatted statement on stack. 
        """
        self.ind += 2
        self.visit_children(node, placement)
        
        # Pop stack if child was not None, otherwise use None
        iffalse = self.stack.pop() if node.iffalse is not None else None
        iftrue = self.stack.pop() if node.iftrue is not None else None

        # Is false branch an empty statement? 
        # If so, create empty formatted statement. 
        if not astlib.branch_empty(node.iffalse):
            iffalse = self._make_statement(node.iffalse, iffalse)

        if not astlib.branch_empty(node.iftrue):
            iftrue = self._make_statement(node.iftrue, iftrue)

        # Pop formatted condition
        cond = self.stack.pop()

        self.ind -= 2
        
        # Build string
        pfx = " "*self.ind
        txt  = pfx + "if ("+cond+") begin\n"
        if iftrue is not None:
            # If branch is not None
            txt += iftrue + "\n"
            txt += pfx + "end" 
        else:
            # If branch is empty
            txt += pfx + "end" 
        if iffalse is not None:
            # Else branch is not None
            # Else branch is an If statement, unindent, omit begin-end
            if isinstance(node.iffalse, c_ast.If):
                txt += " else "
                txt += self._unindent_if_chain(iffalse, 2) #  + "\n"
            else:
                txt += " else begin\n"
                txt += iffalse + "\n"
                txt += pfx + "end"
        
        self.stack.append(txt)

    def visit_Switch(self, node, placement):
        """
        Handles switch statement. 
        """
        # Go through cases, check them
        last_num = len(node.stmt.block_items)-1
        for num, c in enumerate(node.stmt.block_items):
            if isinstance(c, c_ast.Break):
                # case
                self._check_case(c)
            else:
                # default, check only if it is not last
                if num!=last_num:
                    self._check_case(c)

        # stmt is always a compound holding cases
        self.ind +=2
        self.visit_children(node, placement)

        body = self.stack.pop()
        cond = self.stack.pop().lstrip().rstrip()

        body = self._make_statement(node.stmt, body)
        
        self.ind -= 2

        # Build string
        pfx = " "*self.ind
        txt = pfx + "case ("+cond+")\n"
        
        txt += body + "\n"

        txt += pfx + "endcase\n"

        self.stack.append(txt)

    def visit_Case(self, node, placement):
        """
        Handles case statements. 

        Case statements have a stmt member which is a list of statements. 
        """
        # stmts is a list of statements
        
        self.ind += 2
        self.visit_children(node, placement)
        self.ind -= 2

        # Get statements
        lst = []
        for _ in range(len(node.stmts)):
            lst.append(self.stack.pop())

        # Get value
        val = self.stack.pop()

        pfx = " "*self.ind
        txt = pfx + val 
        
        # Is this the last case before actual statements? 
        if len(lst)>0:
            txt += ": "
        else: 
            txt += ", "

        if node.stmts is not None and len(node.stmts)>0:
            first = True
            txt += "begin\n"
            self.ind += 2
            for n, s in zip(node.stmts, reversed(lst)):
                # Skip breaks
                if isinstance(n, c_ast.Break):
                    continue
                stxt = self._make_statement(n, s)
                if len(stxt)>0:
                    if first:
                        first = False
                    else:
                        txt += "\n"
                # Indent expressions, add semicolon
                txt += stxt
            self.ind -= 2
            txt += "\n" + pfx + "end"
            
        self.stack.append(txt)

    def visit_Default(self, node, placement):
        """
        Default case. 
        """
        # stmts is a list of statements
        
        self.ind += 2
        self.visit_children(node, placement)
        self.ind -= 2

        # Get statements
        lst = []
        for _ in range(len(node.stmts)):
            lst.append(self.stack.pop())
        
        if len(lst)>0 and len(lst[0])>0:
            pfx = " "*self.ind
            txt = pfx + "default: "
            if node.stmts is not None:
                first = True
                txt += "begin\n"
                self.ind += 2
                for n, s in zip(node.stmts, reversed(lst)):
                    # Skip breaks
                    if isinstance(n, c_ast.Break):
                        continue
                    stxt = self._make_statement(n, s)
                    if len(stxt)>0:
                        if first:
                            first = False
                        else:
                            txt += "\n"
                    # Indent expressions, add semicolon
                    txt += stxt
                self.ind -= 2
                txt += "\n" + pfx + "end"

            self.stack.append(txt)
        else:
            self.stack.append("\n")

    def visit_Break(self, node, placement):
        """
        Dump a break. If any break comes through, compiler will signal an error. 
        """
        self.stack.append("break")

    def visit_For(self, node, placement):
        """
        Dump a for loop. 

        Panics if init, cond, or next are expression lists. 
        """
        self.ind += 2
        self.visit_children(node, placement)
        self.ind -= 2

        self._is_exprlist(node.init)
        self._is_exprlist(node.cond)
        self._is_exprlist(node.next)

        stmt = self.stack.pop()
        nxt = self.stack.pop()
        cond = self.stack.pop()
        init = self.stack.pop()
        
        pfx = " "*self.ind
        txt = pfx + "for("+init+"; "+cond+"; "+nxt+") begin\n"
        txt += stmt + "\n"
        txt += pfx + "end"

        self.stack.append(txt)

    def visit_While(self, node, placement):
        """
        Dump a while loop. 

        Panics if cond is an expression list. 
        """
        self.ind += 2
        self.visit_children(node, placement)
        self.ind -= 2

        self._is_exprlist(node.cond)
        
        stmt = self.stack.pop()
        cond = self.stack.pop()
        
        pfx = " "*self.ind
        txt = pfx + "while("+cond+") begin\n"
        txt += stmt + "\n"
        txt += pfx + "end"

        self.stack.append(txt)

    def visit_ExprList(self, node, placement):
        """
        Handles expression list. Pushes formatted statement on stack. 
        """
        self.visit_children(node, placement)

        lst = []
        for ndx in range(len(node.exprs)):
            lst.append(self.stack.pop())

        txt = ", ".join(reversed(lst))

        self.stack.append(txt)

    def visit_FuncCall(self, node, placement):
        """
        Handles function call. Pushes formatted statement on stack.  

        Special function named VA_LITERAL_OUTPUT is replaced
        with its first argument evaluated as a constant and treated 
        as a statement. 

        Special function VA_INLINE_OUTPUT behaves the same, except that 
        its output is treated as an expression (no indentation). 

        C functions are translated according to fn_xlat member. 
        If no entry is found no translation is performed. 
        """
        self.visit_children(node, placement)

        args = self.stack.pop()
        name = self.stack.pop()

        if name in [ "VA_LITERAL_OUTPUT", "VA_INLINE_OUTPUT" ]:
            txt = evaluate.eval_const(node.args.exprs[0])
            if name == "VA_LITERAL_OUTPUT":
                txt = (" "*self.ind) + txt
        elif name == "VA_ROW_COMMENT":
            txt = evaluate.eval_const(node.args.exprs[0])
            txt = (" "*self.ind) + "// " + txt
        else:
            # Translate builtin function names
            if name in self.fn_xlat:
                name = self.fn_xlat[name]

            txt = name + "(" + args + ")"

        self.stack.append(txt)

    def visit_Return(self, node, placement):
        """
        Handles return statements. Pushes formatted statement on stack.  
        """
        raise Exception(str(node.coord)+" : Cannot handle return statements. Convert them before code output.")

    def visit_Decl(self, node, placement):
        """
        Handles declarations. Pushes formatted statement on stack.  

        Panic on unsupported type. 
        """
        if not (
            isinstance(node.type, c_ast.TypeDecl) and
            isinstance(node.type.type, c_ast.IdentifierType)
        ):
            print(dump_c(node))
            raise Exception(str(node.coord)+" : Unsupported construct")
        
        # Retrieve Verilog-A type
        type_name = node.type.type.names
        if not isinstance(type_name, list):
            print(dump_c(node))
            raise Exception(str(node.coord)+" : Unsupported type")
        t = type_name[0]
        if t=="double":
            vatype="real"
        elif t=="int":
            vatype="integer"
        else:
            print(dump_c(node))
            raise Exception(str(node.coord)+" : Unsupported type")

        txt = (" "*self.ind) + vatype + " " + node.name
        if node.init is not None:
            # Format initialization
            self.visit_dispatcher(node.init, Placement(node, "init"))
            init = self.stack.pop()
            txt += " = " + init     
        txt += ";"
        
        self.stack.append(txt)

    def __call__(self, *args, **kwargs):
        self.ind = self.indent
        self.stack = []

        NodeVisitor.__call__(self, *args, **kwargs)

        return self.stack.pop()
