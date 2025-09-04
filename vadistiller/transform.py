# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import copy
from pycparser import c_ast, c_parser, c_generator

from .astlib import *
from .compiler import *
from . import evaluate

__all__ = [ 
    "wrap_in_compound", "split_chain_assignments", 
    "move_assignments_from_conditions", 
    "move_assignments_from_assignments", "fold_ifs", 
    "compact_compound", "compact", 
    "eliminate_model_loop", "eliminate_instance_loop", 
    "ignored_parameter_reduction", "nonexistent_field_reduction", 
    "SubstituteValues", "VariableTranslator", "StructRefTranslator", 
    "remove_non_va_declarations", "inline_function", 
    "indent_text", "eliminate_declarations", 
    "eliminate_assignments", "remove_mfactor_scaling", 
    "find_if_chain_active_branch", 
    "remove_loop", "eliminate_loop", "eliminate_assignment", 
    "case_to_if", "dereference_call_arguments", 
    "remove_addressof_from_call_arguments", 
    "remove_dereference_from_variable", 
    "find_for", "if_continue_tail_transform", 
    "unroll_for", 
    "scalarize_indexed_arrays", 
    "remove_between_labels", "remove_gotos", 
    "convert_pp"
] 

def nowrap_nodes(node):
    """
    Return True if node is a break/continue/return/goto node.  
    """
    return (
        isinstance(node, c_ast.Break) or
        isinstance(node, c_ast.Continue) or
        isinstance(node, c_ast.Return) or 
        isinstance(node, c_ast.Goto) 
    )

def wrap_in_compound(ast):
    """
    Wrap if, else, for, while, and do while body in compound. 

    Do not wrap continue, break, and return. 
    """
    for(node, placement, _) in Hierarchy(ast).matches(
        lambda node: (
            isinstance(node, c_ast.If) or 
            isinstance(node, c_ast.DoWhile) or 
            isinstance(node, c_ast.While) or 
            isinstance(node, c_ast.For)
        )
    ):
        if isinstance(node, c_ast.If):
            if (
                node.iftrue is not None and 
                not isinstance(node.iftrue, c_ast.Compound) and
                not nowrap_nodes(node.iftrue)
            ):
                node.iftrue = c_ast.Compound([node.iftrue])
            if (
                node.iffalse is not None and 
                not isinstance(node.iffalse, c_ast.Compound) and 
                not nowrap_nodes(node.iffalse)
            ):
                node.iffalse = c_ast.Compound([node.iffalse])
        else:
            if (
                node.stmt is not None and 
                not isinstance(node.stmt, c_ast.Compound) and
                not nowrap_nodes(node.stmt)
            ):
                node.stmt = c_ast.Compound([node.stmt])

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
            # Block may be empty (indicated by None)
            if node.block_items is None:
                continue
            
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

def move_assignments_from_conditions(ast):
    """
    Transform
      if (expr(a=b)) ...
    into
      a=b;
      if (expr(a)) ...
    """
    while True:
        replaced = False
        for(node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            assignment = None
            for na, pa, _ in Hierarchy(Placement(node, "cond")).matches(
                lambda node: isinstance(node, c_ast.Assignment)
            ):
                pa.replace(copy.deepcopy(na.lvalue))
                assignment = na
                break
            
            if assignment is not None: 
                placement.replace(
                    c_ast.Compound(
                        [ assignment, node ]
                    )
                )
                replaced = True
                break
        
        if not replaced:
            break

def move_assignments_from_assignments(ast):
    """
    Transform
      a=...(b=c)...
    into
      b=c;
      a=...b...
    
    Assumes assignment is inside a compound statement,  
    inside a case, or under a label. 
    """
    while True:
        replaced = False
        # Find a compound or a case
        for(node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Compound) or
            isinstance(node, c_ast.Case) or 
            isinstance(node, c_ast.Label)
        ):
            # Get statements list
            is_label = False
            if isinstance(node, c_ast.Compound):
                stmts = node.block_items
            elif isinstance(node, c_ast.Label):
                # Prepare a list of statements for newly created compound
                stmts = [ node.stmt ]
                is_label = True
            else:
                stmts = node.stmts
            
            if stmts is None:
                    continue
            
            # Go through statements
            for ndx, stmt in enumerate(stmts):
                if isinstance(stmt, c_ast.Assignment):
                    # Found an assignment, check RHS
                    assignment = None
                    for na, pa, _ in Hierarchy(Placement(stmt, "rvalue")).matches(
                        lambda node: isinstance(node, c_ast.Assignment)
                    ):
                        assignment = na
                        pa.replace(copy.deepcopy(na.lvalue))
                        break
                    
                    # Insert sub assignment before assignment
                    if assignment is not None:
                        stmts.insert(ndx, assignment)
                        replaced = True
                    
                    # Label needs special handling 
                    # Put newly created compund under the label
                    if is_label:
                        node.stmt = c_ast.Compound(stmts)
                
                if replaced:
                    break
            if replaced:
                break
        
        if not replaced:
            break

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
    elif isinstance(ast, c_ast.Case):
        blk = [n for n in ast.stmts if not isinstance(n, c_ast.EmptyStatement)]
        if len(blk)<len(ast.stmts):
            ast.stmts = blk
            return True

    return False

def compact(ast):
    """.
    Compact *ast* by removing empty statements from ifs, whiles, and do-whiles. 
    Remove unnecessary nested compound statements. 
    Remove empty if and else branches, whiles, and do-whiles. 
    Remove whiles and do-whiles with a False condition. 
    Remove compounds from if statements if they contain only one statement. 
    Merge compounds and statements into lists of statements in case and default. 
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

        # Remove empty statements from cases
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Case)
        ):
            change = change or compact_compound(node)

            # Merge compounds into parent case
            blk = []
            for stmt in node.stmts:
                if isinstance(stmt, c_ast.Compound):
                    blk.extend(stmt.block_items)
                    change = True
                else:
                    blk.append(stmt)
            node.stmts = blk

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
                # or if condition does not contain function calls (can have side effects)
                nocalls = True
                for n1, p1, _ in Hierarchy(placement).matches(
                    lambda node: isinstance(node, c_ast.FuncCall)
                ):
                    nocalls = False
                    break

                if evaluate.eval_expr(node.cond) is not None or nocalls: 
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

    # Join stements under case/default into a list
    for (node, placement, _) in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Case) or
        isinstance(node, c_ast.Default)
    ):
        lst = []
        for stmt in node.stmts:
            if isinstance(stmt, c_ast.Compound):
                lst += stmt.block_items
            else:
                lst.append(stmt)
            node.stmts = lst

    # Remove compunds with single statements from ifs
    change = True
    while change:
        change = False
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.If)
        ):
            if (
                node.iftrue is not None and 
                isinstance(node.iftrue, c_ast.Compound)
            ):
                if len(node.iftrue.block_items)==1:
                    node.iftrue = node.iftrue.block_items[0]
                    change = True
            
            if (
                node.iffalse is not None and 
                isinstance(node.iffalse, c_ast.Compound)
            ):
                if len(node.iffalse.block_items)==1:
                    node.iffalse = node.iffalse.block_items[0]
                    change = True

def eliminate_model_loop(func, in_model_var):
    """
    Eliminate model loop. 
    
    *in_model_var* is the name of the setup() argument 
    via which the GENmodel pointer is passed. 

    Returns the name of the variable holding the model structure 
    pointer in the loop. 
    """
    # Look for assignment of inModelVal, get model variable name
    # <type1> modelVar = (type2 *) in_model_var;
    node, placement, _ = Hierarchy(func).first(
        lambda node: isinstance(node, c_ast.Decl) and
            isinstance(node.init, c_ast.Cast) and
            isinstance(node.init.expr, c_ast.ID) and 
            node.init.expr.name == in_model_var
    )
    if not node:
        return None
    
    model_var = node.name
    
    # Look for model loop, splice loop's body into parent
    (node, placement, _) = Hierarchy(func.body).first(
        lambda node: isinstance(node, c_ast.For) and 
            isinstance(node.next, c_ast.Assignment) and 
            isinstance(node.next.lvalue, c_ast.ID) and
            node.next.lvalue.name == model_var
    )

    # Not found, maybe model_var is the initial value
    if node is None:
        (node, placement, _) = Hierarchy(func.body).first(
        lambda node: isinstance(node, c_ast.For) and 
            isinstance(node.init, c_ast.Assignment) and 
            isinstance(node.init.rvalue, c_ast.ID) and
            node.init.rvalue.name == model_var
        )   
        model_var = node.next.lvalue.name

    placement.replace(node.stmt)
    
    return model_var

def eliminate_instance_loop(func, model_var):
    """
    Eliminate instance loop. 
    
    *model_var* is the name of the setup() argument 
    via which the GENmodel pointer is passed. 

    Returns the name of the variable holding the instance 
    structure pointer in the loop. 
    """
    # Look for instance for loop
    # for(instanceVar=modelVar->...;  ...; instanceVar=...)
    (node, placement, _) = Hierarchy(func.body).first(
        lambda node: isinstance(node, c_ast.For) and
            isinstance(node.next, c_ast.Assignment) and
            isinstance(node.next.lvalue, c_ast.ID) and
            isinstance(node.init, c_ast.Assignment) and
            isinstance(node.init.rvalue, c_ast.StructRef) and
            isinstance(node.init.rvalue.name, c_ast.ID) and
            node.init.rvalue.name.name == model_var and
            isinstance(node.init.lvalue, c_ast.ID) and
            node.init.lvalue.name == node.next.lvalue.name
    )

    if not node:
        # Try NGSpice 
        # DIOinstances(inst) .. ((DIOinstance *)((inst)->gen.GENinstances))
        # DIOnextInstance(inst) .. ((struct sDIOinstance *)((inst)->gen.GENnextInstance))
        (node, placement, _) = Hierarchy(func.body).first(
            lambda node: isinstance(node, c_ast.For) and
                isinstance(node.next, c_ast.Assignment) and
                isinstance(node.next.lvalue, c_ast.ID) and
                isinstance(node.init, c_ast.Assignment) and
                isinstance(node.init.rvalue, c_ast.Cast) and
                isinstance(node.init.rvalue.expr, c_ast.StructRef) and
                isinstance(node.init.rvalue.expr.name, c_ast.StructRef) and
                isinstance(node.init.rvalue.expr.name.name, c_ast.ID) and
                node.init.rvalue.expr.name.name.name == model_var and
                isinstance(node.init.lvalue, c_ast.ID) and
                node.init.lvalue.name == node.next.lvalue.name
        )
    
    if not node:
        return None
    
    placement.replace(node.stmt)
    
    # Return instance variable
    return node.next.lvalue.name

def ignored_parameter_reduction(ast, iptab, mptab, instance_var, model_var):
    """
    Removes from *ast* all assignments to ignored instance 
    and model parameters. 

    *iptab* and *mptab* are instance and model parameter tables. 
    *instance_var* and *model_var* are the names of pointers to 
    instance and model data structures. 

    If *instance_var* is None ignored instance parameters are not 
    processed. 
    """
    # Assume ignored parameters are not given
    ignored_model = set()
    ignored_instance = set()
    xlat = {}
    for p in iptab:
        if not p["ignore"]:
            continue
        if "givenFlag" not in p:
            continue
        given = p["givenFlag"]
        if given is None:
            continue
        
        xlat[("instance", given)] = False
        ignored_instance.add(p["memberName"])
        ignored_instance.add(given)

    for p in mptab:
        if not p["ignore"]:
            continue
        if "givenFlag" not in p:
            continue
        given = p["givenFlag"]
        if given is None:
            continue
        
        xlat[("model", given)] = False
        ignored_model.add(p["memberName"])
        ignored_instance.add(given)

    varxlat = {
        model_var: "model", 
    }
    if instance_var is not None:
        varxlat[instance_var] = "instance"
    
    fold_ifs(ast, xlat, varxlat)

    # Remove all assignments to ignored parameter members
    # Also remove instance and model fields that are not listed in the namespace
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Assignment) and
        isinstance(node.lvalue, c_ast.StructRef) and 
        isinstance(node.lvalue.name, c_ast.ID) and 
        isinstance(node.lvalue.field, c_ast.ID) and (
            (
                instance_var is not None and 
                node.lvalue.name.name == instance_var and 
                node.lvalue.field.name in ignored_instance 
            ) or (
                node.lvalue.name.name == model_var and 
                node.lvalue.field.name in ignored_model 
            )
        )
    ):
        placement.replace(c_ast.EmptyStatement())

def nonexistent_field_reduction(ast, icname, mcname, instance_var, model_var):
    """
    Remove from *ast* all assignments to instance and model fields that are 
    not listed in the corresponding C namespace, i.e. removes ignored fields. 

    *icname* and *mcname* are the instance and models structure C namespaces. 

    *instance_var* and *model_var* are the names of pointers to 
    instance and model data structures. 

    If *instance_var* is None nonexistent instance fields are not reduced. 
    """
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Assignment) and
        isinstance(node.lvalue, c_ast.StructRef) and 
        isinstance(node.lvalue.name, c_ast.ID) and 
        isinstance(node.lvalue.field, c_ast.ID) and (
            (
                instance_var is not None and 
                node.lvalue.name.name == instance_var and 
                node.lvalue.field.name not in icname
            ) or (
                node.lvalue.name.name == model_var and 
                node.lvalue.field.name not in mcname
            )
        )
    ):
        placement.replace(c_ast.EmptyStatement())

class SubstituteValues(NodeVisitor):
    """ 
    Simple variable substitution. Values are eiter integers 
    or floats. Translator. *xlat* is a dictionary translating 
    names into values. 

    Keys of the form (None, *name*) are equivalent to *name*. 

    See NodeVisitor class on how to invoke the translator. 
    """
    def __init__(self, xlat):
        self.xlat = xlat

    def visit_ID(self, node, placement):
        """
        Visiting identifiers. 
        Renames it if a match is found in *xlat*.  
        """
        if node.name in self.xlat:
            val = self.xlat[node.name]
        elif (None, node.name) in self.xlat:
            val = self.xlat[(None, node.name)]
        else:
            val = None
        if val is not None:
            if isinstance(val, int):
                placement.replace(c_ast.Constant("int", str(val)))
            else:
                placement.replace(c_ast.Constant("double", str(val)))
        
class VariableTranslator(NodeVisitor):
    """ 
    Simple variable name translator. *xlat* is a dictionary 
    translating old names into new ones. 

    See NodeVisitor class on how to invoke the translator. 
    """
    def __init__(self, xlat):
        self.xlat = xlat

    def visit_ID(self, node, placement):
        """
        Visiting identifiers. 
        Renames it if a match is found in *xlat*.  
        """
        if node.name in self.xlat:
            node.name = self.xlat[node.name]
        
class StructRefTranslator(NodeVisitor):
    """
    Translates structure member references of the form ptr->field
    and identifiers. 
    
    For ptr->field ptr is first translated via *varxlat* into a 
    category which is then used in *fieldxlat*. 

    Keys in *fieldxlat* are of the form (category, field name). 
    Values are Verilog-A translations of fields. 

    For identifiers translation is performed by looking up 
    the identifier name key in *fieldxlat* which yields the 
    Verilog-A translation of an identifier. 

    The *encountered* member holds the set of all encountered 
    struct references (var name, field name) and 
    IDs (var name, None) that were replaced. 
    """
    def __init__(self, varxlat, fieldxlat):
        self.varxlat = varxlat
        self.fieldxlat = fieldxlat
        self.encountered = set()
        NodeVisitor.__init__(self)

    def visit_StructRef(self, node, placement):
        varName = self.varxlat.get(node.name.name, None)
        if varName is not None: 
            xlat = self.fieldxlat.get((varName, node.field.name), None)
            if xlat is not None:
                placement.replace(c_ast.ID(name=xlat))
                self.encountered.add((varName, node.field.name))
    
    def visit_ID(self, node, placement):
        varName = node.name
        if varName is not None: 
            xlat = self.fieldxlat.get(varName, None)
            if xlat is not None:
                placement.replace(c_ast.ID(name=xlat))
                self.encountered.add((varName, None))

def remove_non_va_declarations(ast):
    """
    Removes declarations of variables whose type does not have 
    a representation in Verilog-A.  
    """
    for (node, placement, _) in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Compound)
    ):
        for (dcl, dclp, _) in Hierarchy(node).matches(
            lambda node: isinstance(node, c_ast.Decl) and (   
                not (
                    isinstance(node.type, c_ast.TypeDecl) and
                    isinstance(node.type.type, c_ast.IdentifierType) and 
                    len(node.type.type.names)==1 and 
                    node.type.type.names[0] in ["int", "double"]
                )
            )
        ):
            dclp.replace(c_ast.EmptyStatement())

def inline_function(funcdef, target_ast, no_prefix=[], locals_prefix="inlined_", n=0, retval_name=None):
    """
    Inlines function definition *funcdef* in *target_ast*. 
    Prefixes all local declarations that clash with with 
    passed arguments with *locals_prefix*. An exception are local 
    declarations listen in *no_prefix*. 

    Inlines the *n*-th call where 0 corresponds to the first call. 

    For non-void functions stores return value in *retval_name* 
    and substitutes *retval_name* in place of the function call. 

    Assumes one return statement at the end of the body. 
    Assumes arguments passed by value are never assigned to. 
    """
    # Make a copy of function definition
    funcdef = copy.deepcopy(funcdef)

    # Collect arguments from declaration
    decl_args = [arg.name for arg in funcdef.decl.type.args.params]

    # Get declaration name
    name = funcdef.decl.name

    # Find n-th call
    cnt = 0
    found = False
    for call, call_placement, call_history in Hierarchy(target_ast).matches(
        lambda node: isinstance(node, c_ast.FuncCall) and 
        isinstance(node.name, c_ast.ID) and 
        node.name.name == name
    ):
        if n==cnt:
            found = True
            break

        cnt += 1
    
    if not found:
        return

    # Collect arguments passed at call, extract all identifiers
    args_set = set()
    for n1, p1, _ in Hierarchy(call.args).matches(
        lambda node: isinstance(node, c_ast.ID)
    ):
        args_set.add(n1.name)

    # Rename all local declarations that conflict with arguments. 
    # Prepend with locals_prefix. 

    # Collect all local declarations and rename them if they clash with 
    # any identifier passed in the arguments list of the call
    xlat = {}
    no_prefix = set(no_prefix)
    for node, placement, hist in Hierarchy(funcdef.body).matches(
        lambda node: isinstance(node, c_ast.Decl)
    ):
        varname = node.name
        if varname not in args_set:
            continue
        if varname in no_prefix:
            continue
            
        newname = locals_prefix+varname
        node.name = newname
        xlat[varname] = newname
    
    # Translate identifiers
    VariableTranslator(xlat)(funcdef.body)
    
    # Get return value type
    rettype = "void"
    if (
        isinstance(funcdef.decl.type, c_ast.FuncDecl) and 
        isinstance(funcdef.decl.type.type, c_ast.TypeDecl) and 
        isinstance(funcdef.decl.type.type.type, c_ast.IdentifierType)
    ):  
        rettype = funcdef.decl.type.type.type.names[0]

    if rettype!="void" and retval_name is None:
        raise Exception(str(funcdef.coord)+" : need a variable for storing the return value.")

    
    # Format call as text
    call_txt = dump_c(call)
    if retval_name is not None:
        call_txt += " -> "+retval_name

    # Collect arguments, create translator
    xlat = { name: expr for name, expr in zip(decl_args, call.args.exprs) }

    # Make a copy of declaration body
    body = funcdef.body

    # Process return, assume single return at function end
    if (
            isinstance(body, c_ast.Compound) and 
            len(body.block_items)>0 and
            isinstance(body.block_items[-1], c_ast.Return)
    ):
        if rettype == "void":
            # Remove trailing return for void functions
            body.block_items = body.block_items[:-1]
        else:
            # Replace return with assignment
            body.block_items[-1] = c_ast.Assignment("=", 
                c_ast.ID(retval_name), 
                body.block_items[-1].expr
            )

    # Substitute caller args
    for node, placement, _ in Hierarchy(body).matches(
        lambda node: isinstance(node, c_ast.ID)
    ): 
        if node.name in xlat:
            placement.replace(xlat[node.name])

    if rettype=="void":
        # Void function call, just replace the call
        call_placement.replace(
            c_ast.Compound([
                ccex('VA_LITERAL_OUTPUT("// inlined: '+call_txt+'")'), 
                body, 
                ccex('VA_LITERAL_OUTPUT("// end of inlined: '+call_txt+'")'), 
            ])
        )
    else:
        # Function returns a value, go up the hierarchy until you reach a compound statement or a case
        par = None
        ndx = None
        for h in reversed(call_history):
            if isinstance(h.parent, c_ast.Compound):
                par = h.parent
                ndx = h.ndx
                items = par.block_items
                break
            if isinstance(h.parent, c_ast.Case):
                par = h.parent
                ndx = h.ndx
                items = par.stmts
                break
        
        # Replace call with stored return value
        call_placement.replace(c_ast.ID(retval_name))

        # Inline function body before the statement with the call
        items.insert(ndx, ccex('VA_LITERAL_OUTPUT("// inlined: '+call_txt+'")'))
        items.insert(ndx+1, body)
        items.insert(ndx+2, ccex('VA_LITERAL_OUTPUT("// end of inlined: '+call_txt+'")'))
        
def indent_text(ind, txt):
    """
    Indent *txt* by *ind* spaces. 
    """
    pfx = " "*ind
    return "\n".join([pfx+l for l in txt.strip().split("\n")])

def eliminate_declarations(ast, name):
    """
    Removes declarations of variable *name*.  
    """
    for (node, placement, _) in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Decl) and
        node.name == name
    ):
        placement.replace(c_ast.EmptyStatement())

def eliminate_assignments(ast, name, wildcard=None):
    """
    Removes assignments to variable *name*. 
    If *wildcard* is given, name must be a compiled AST pattern 
    for matching the lvalue. 
    """
    if wildcard is None:
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
            isinstance(node.lvalue, c_ast.ID) and 
            node.lvalue.name == name
        ):
            placement.replace(c_ast.EmptyStatement())
    else:
        for (node, placement, _) in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Assignment) and
            compare_nodes(node.lvalue, name, wildcard)
        ):
            placement.replace(c_ast.EmptyStatement())

def remove_mfactor_scaling(ast, pattern, wildcard=None):
    """
    Remove multiplication and division with *pattern*. The wildcard in
    the *pattern* is given by *wildcard*. 
    """
    # Remove a*pat and pat*a
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.BinaryOp) and 
        node.op == "*"
    ):
        if compare_nodes(node.left, pattern, wildcard):
            placement.replace(node.right)
        elif compare_nodes(node.right, pattern, wildcard):
            placement.replace(node.left)

    # Remove a/pat
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.BinaryOp) and 
        node.op == "/"
    ):
        if compare_nodes(node.right, pattern, wildcard):
            placement.replace(node.left)

    # Remove a*=pat and a/=pat
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Assignment) and 
        node.op in [ "*=", "/=" ]
    ):
        # Replace with lvalue in case this is in an expression
        # This function can be called on asts where nested assignments are present
        if compare_nodes(node.rvalue, pattern, wildcard):
            placement.replace(node.lvalue)

def find_if_chain_active_branch(placement, xlat, struct_vars):
    """
    Find active block in a chain of ifs. 

    Starts search at *placement* of first if. Uses *xlat* and 
    *struct_vars* translator to evaluate condition using 
    evaluate.eval_expr(). 

    Returns placement of the active statement or None if 
    the active branch cannot be identified. 
    """
    node = placement.node()
    if not isinstance(node, c_ast.If):
        return placement
    
    c = evaluate.eval_expr(node.cond, xlat, struct_vars)
    # print(dump_c(node.cond), "=", c)
    # print(xlat)
    if c is None:
        return None
    
    if c and not branch_empty(node.iftrue):
        return find_if_chain_active_branch(Placement(node, "iftrue"), xlat, struct_vars)
    elif not branch_empty(node.iffalse):
        return find_if_chain_active_branch(Placement(node, "iffalse"), xlat, struct_vars)
    else:
        return None

def remove_loop(func, loop_var, ndx):
    """
    Finds *ndx*-th loop that uses *loop_var* in condition and removes it. 
    """
    ii = 0
    for node, placement, _ in Hierarchy(func.body).matches(
        lambda node: isinstance(node, c_ast.For) and
            Hierarchy(node.cond).exists(lambda node1:
                isinstance(node1, c_ast.ID) and 
                node1.name == loop_var
            )
    ):
        if ii==ndx:
            placement.replace(c_ast.EmptyStatement())
            break
        ii += 1
        

def eliminate_loop(func, loop_var, ndx):
    """
    Finds *ndx*-th loop that uses *loop_var* in condition and eliminates it. 
    """
    ii = 0
    for node, placement, _ in Hierarchy(func.body).matches(
        lambda node: isinstance(node, c_ast.For) and
            Hierarchy(node.cond).exists(lambda node1:
                isinstance(node1, c_ast.ID) and 
                node1.name == loop_var
            )
    ):
        if ii==ndx:
            placement.replace(node.stmt)
            break
        ii += 1

def eliminate_assignment(ast, name, ndx):
    """
    Removes *ndx*-th assignment to variable *name*.  
    """
    ii = 0
    for (node, placement, _) in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Assignment) and
        isinstance(node.lvalue, c_ast.ID) and 
        node.lvalue.name == name
    ):
        if ii==ndx:
            placement.replace(c_ast.EmptyStatement())
            break
        ii += 1

def case_to_if(ast):
    """
    Converts swict-case statements into chains of if statements.  
    """
    for node, placement, _ in Hierarchy(ast).matches(
        lambda n: isinstance(n, c_ast.Switch)
    ):
        # Get value on which condition is based
        val = node.cond

        # Collect cases and default case, remove break
        blks = []
        for blk in node.stmt.block_items:
            # (condition, stmts, has_break), for default expr=None
            if isinstance(blk, c_ast.Case):
                expr = blk.expr
                stmts = blk.stmts

            elif isinstance(blk, c_ast.Default):
                expr = None
                stmts = blk.stmts
            
            # Convert to compount
            stmts = c_ast.Compound(stmts)

            # Remove break in the end
            if len(stmts.block_items)>0 and isinstance(stmts.block_items[-1], c_ast.Break):
                stmts.block_items = stmts.block_items[:-1]
                has_break = True
            else:
                has_break = False
            
            # See if any breaks are left
            for n1, _, _ in Hierarchy(stmts).matches(
                lambda n1: isinstance(n1, c_ast.Break)
            ):
                # Panic, break inside case
                print(dump_c(node))
                print("case", dump_c(expr))
                raise Exception("Don't know how to handle break in the middle of a case.")
                
            # Add to list
            if expr is not None:
                cond = c_ast.BinaryOp("==", val, expr)
            else:
                cond = None
            blks.append((cond, stmts, has_break))

        # Force break in last case
        cond, stmts, _ = blks[-1]
        blks[-1] = (cond, stmts, True)

        # Merge cases
        merged = []
        compound_cond = None
        dflndx = None
        for cond, stmts, has_break in blks:
            # Condition is None - this is the default
            if cond is None:
                dflndx = len(merged)
            # For compound condition
            if compound_cond is None:
                # Compound condition is empty, start new compound conditon
                compound_cond = cond
            else:
                # No, add to compound condition if condition is not None (default)
                if cond is not None:
                    compound_cond = c_ast.BinaryOp("||", compound_cond, cond)
            
            if len(stmts.block_items)==0:
                # Empty case, does it have a break
                if has_break: 
                    # Yes, add new compound case, start new compound
                    merged.append((compound_cond, stmts, has_break))
                    compound_cond = None
                # No break - do nothing
            else:
                # Not an empty case, add new compound case, start new compound
                merged.append((compound_cond, stmts, has_break))
                compound_cond = None

        # Construct if chain
        chain = None
        last_if = None

        # Handle cases
        # Zero length case without break makes next case just extends the condition
        for ii in range(len(merged)):
            # Handle default separately
            if ii is dflndx:
                continue
            
            # Get this case data
            cond, _, has_break = merged[ii]

            # Build statements block
            block = []
            for jj in range(ii, len(merged)):
                _, stmts, has_break = merged[jj]

                block = block + stmts.block_items
                if has_break:
                    break
            
            if len(block)==0:
                block = c_ast.EmptyStatement()
            else:
                block = c_ast.Compound(block)
            
            # Create new link in chain
            expr, _, _ = blks[ii]
            link = c_ast.If(cond, block, None)

            # Add to chain
            if chain is None:
                chain = link
            else:
                last_if.iffalse = link
            last_if = link

        # Handle default case
        if dflndx is not None:
            # Build statements block
            block = []
            for jj in range(dflndx, len(merged)):
                expr, stmts, has_break = merged[jj]
                block = block + stmts.block_items
                if has_break:
                    break
            
            if len(block)==0:
                block = None
            else:
                block = c_ast.Compound(block)

            # Add default case
            last_if.iffalse = block
        else:
            # No default
            last_if.iffalse = None

        # Replace switch
        placement.replace(chain)

def dereference_call_arguments(ast, func_name, arg_indices):
    """
    Dereferences arguments with indices *arg_indices* in all calls 
    to function *func_name* within *ast*. 

    This is a preprocessing step when converting function calls 
    to Verilog-A. Arguments passed by reference must be dereferenced
    so that they are correctly translated. The information on which 
    arguments are passed by reference is in the translated function 
    definition. 
    """
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.FuncCall) and 
        isinstance(node.name, c_ast.ID) and
        node.name.name==func_name
    ):
        for ii in arg_indices:
            if ii>=len(node.args.exprs):
                break
            node.args.exprs[ii] = c_ast.UnaryOp("*", node.args.exprs[ii])

def remove_addressof_from_call_arguments(ast, func_name, arg_indices):
    """
    Removes addres of (&) from call arguments with indices *arg_indices* 
    in all calls to function *func_name* within *ast*. 

    This is a preprocessing step when converting function calls 
    to Verilog-A. Arguments passed by reference as addresses must be 
    dereferenced so that they are correctly translated. The information 
    on which arguments are passed by reference is in the translated 
    function definition. 
    """
    for node, placement, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.FuncCall) and 
        isinstance(node.name, c_ast.ID) and
        node.name.name==func_name
    ):
        for ii in arg_indices:
            if ii>=len(node.args.exprs):
                break
            expr = node.args.exprs[ii]
            if (
                isinstance(expr, c_ast.UnaryOp) and
                expr.op=="&"
            ):
                node.args.exprs[ii] = node.args.exprs[ii].expr

def remove_dereference_from_variable(ast, name):
    """
    Remove dereferencing from every occurrence of variable *name* 
    in *ast*. 
    """
    pat = ccex("*"+name)
    for _, pl, _ in Hierarchy(ast).matches(node=pat):
        pl.replace(c_ast.ID(name))

def find_for(ast, n):
    """
    Find *n*-th for loop. 
    
    Return placement or None if not found. 
    """
    cnt = 0
    for _, pl, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.For)
    ):
        if n==cnt:
            return pl

        cnt += 1
    
    return None

def if_continue_tail_transform(ast):
    """
    Transform
      { if (cond) continue; ... }
    into
      { if (!cond) { ... } }
    """
    while True:
        n, p, h = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.If) and 
            isinstance(node.iftrue, c_ast.Continue)
        )
        if n is None:
            return
        
        # Negate condition
        n.cond = c_ast.UnaryOp("!", n.cond)

        # Collect trailing statements, assume parent is Compound
        trailing = p.parent.block_items[p.ndx+1:]
        p.parent.block_items = p.parent.block_items[:p.ndx+1]

        # Put trailing sttements under if
        n.iftrue = c_ast.Compound(trailing)

def unroll_for(placement, has_exit_cond=True, count=None, keep_counter=True):
    """
    Unroll for loops with a fixed number of iterations.  

    If *has_exit_cond* is True the last staement of the loop 
    is an if-break for leaving the loop. 

    *count* is the number of times the loop should be unrolled. 
    None means that the number of times will be deduced from 
    start and stop value. 

    *keep_counter* forces the counter variable to be included 
    in the unrolled loop. 

    Takes for loop's placement as input. 
    """
    node = placement.node()
    found = False
    if compare_nodes(node, ccblk("for(_ = _ ; _ < _ ; _++) _;"), "_"):
        init = node.init
        cond = node.cond
        nxt = node.next
        stmt = node.stmt
        found = True
    elif compare_nodes(node, ccblk("for(_ = _ ; _ <= _ ; _++) _;"), "_"):
        init = node.init
        cond = node.cond
        nxt = node.next
        stmt = node.stmt
        found = True

    if found:
        # Translate nxt++ into nxt = nxt + 1
        if isinstance(nxt, c_ast.UnaryOp) and nxt.op in [ "++", "p++"]:
            nxt = c_ast.Assignment("=", 
                nxt.expr, 
                c_ast.BinaryOp("+", nxt.expr, c_ast.Constant("int", "1"))
            )

        start = None
        end = None
        # Get initial loop counter value
        if isinstance(init, c_ast.Assignment):
            start = evaluate.eval_const(init.rvalue)

        if start is None and count is None:
            raise Exception("Cannot unroll for loop. Need count.") 

        # Get stop value
        if isinstance(cond, c_ast.BinaryOp) and cond.op=="<":
            end = evaluate.eval_const(cond.right)-1
        elif isinstance(cond, c_ast.BinaryOp) and cond.op=="<=":
            end = evaluate.eval_const(cond.right)
            
        if end is None and count is None:
            raise Exception("Cannot unroll for loop. Need count.")
        
        # Counter name
        counter_name = cond.left.name 

        # How many times to unroll
        if count is None:
            repetitions = end-start+1
        else:
            repetitions = count

        # Last statement in the loop should be an if/break or if/goto. 
        # Remove it and extract the condition. 
        if has_exit_cond and isinstance(stmt.block_items[-1], c_ast.If):
            exit_cond = stmt.block_items[-1].cond
            stmt.block_items = stmt.block_items[:-1]
        
        # Unroll
        blk = []
        ii = start
        
        # Cannot replace counter with concrete values
        if keep_counter:
            blk.append(init)
        
        for _ in range(repetitions):
            loop_iter =  c_ast.Compound([copy.deepcopy(stmt)])
            # Can we replace counter with concrete values 
            if ii is not None:
                # Yes, replace it
                for n1, pl1, _ in Hierarchy(loop_iter).matches(
                    lambda node: isinstance(node, c_ast.ID) and 
                    node.name==counter_name                     
                ):
                    pl1.replace(c_ast.Constant("int", str(ii)))
            
            # We cannot replace counter with concrete values or we want to keep the counter
            if ii is None or keep_counter: 
                # Add counter increment statement
                incr_iter = copy.deepcopy(nxt)
                # Can we replace counter with concrete value
                if ii is not None:
                    # Do it, but only on RHS
                    for n1, pl1, _ in Hierarchy(incr_iter).matches(
                        lambda node: isinstance(node, c_ast.Assignment)
                    ):
                        for n2, pl2, _ in Hierarchy(n1.rvalue).matches(
                            lambda node: isinstance(node, c_ast.ID) and 
                            node.name==counter_name      
                        ):
                            pl2.replace(c_ast.Constant("int", str(ii)))
                loop_iter.block_items.append(incr_iter)
            
            # Start with no condition
            test_cond = None

            # Loop stops depending on some variable whose value is not known before runtime
            # or we are forced to keep the counter variable. 
            if start is None or end is None or keep_counter:
                # Add loop condition. 
                test_cond = cond
            
            # Do we have an exit condition (if .. break as last statement in loop)
            if has_exit_cond:
                # Add negated exit ondition
                if test_cond is None:
                    test_cond = c_ast.UnaryOp("!", exit_cond)
                else: 
                    test_cond = c_ast.BinaryOp("&&", test_cond, c_ast.UnaryOp("!", exit_cond))

            # Unrolled loop body wrapped in condition
            if test_cond is not None:
                blk.append(c_ast.If(copy.deepcopy(test_cond), loop_iter, None))
            else:
                blk.append(loop_iter)
            
            if ii is not None:
                ii += 1
            
        placement.replace(c_ast.Compound(blk))
        

def scalarize_indexed_arrays(ast):
    """
    Converts a[i] into a_i where i is an integer. 
    """
    pat = ccex("_[_]")
    for n, p, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
        var = n.name.name
        ndx = evaluate.eval_expr(n.subscript)
        if ndx is not None:
            p.replace(
                c_ast.ID(var+"_"+str(ndx))
            )

def remove_between_labels(ast, l1, l2):
    """
    Removes code between labels *l1* and *l2* in *ast*. 
    """
    # Find label l1
    n1, p1, _ = Hierarchy(ast).first(
        lambda node: isinstance(node, c_ast.Label) and 
        node.name==l1
    )
    if n1 is not None:
        blk = p1.parent
        if isinstance(blk, c_ast.Compound):
            # Within same block find l2
            n2, p2, _ = Hierarchy(blk).first(
                lambda node: isinstance(node, c_ast.Label) and 
                node.name==l2
            )
            if n2 is not None:
                blk.block_items = blk.block_items[:p1.ndx] + blk.block_items[p2.ndx:]

def remove_gotos(ast, l):
    """
    Remove all gotos to label *l* in *ast*. 
    """
    for n, p, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.Goto) and 
        node.name==l
    ):
        p.replace(c_ast.EmptyStatement())

def convert_pp(ast, name, pre=False):
    """
    Converts 
        name++ 
    into 
        name = name + 1
    
    If pre is True, converts ++name. 
    """
    for n, p, _ in Hierarchy(ast).matches(
        lambda node: isinstance(node, c_ast.UnaryOp) and 
        (node.op == "++" if pre else node.op == "p++") and
        isinstance(node.expr, c_ast.ID) and
        node.expr.name == name
    ):
        p.replace(c_ast.Assignment("=", c_ast.ID(name), 
            c_ast.BinaryOp("+", c_ast.ID(name), c_ast.Constant("int", "1"))
        ))
    