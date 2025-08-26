# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast, c_parser, c_generator
import copy

from .compiler import dump_c

__all__ = [
    "Placement", "Children", "Hierarchy", 
    "func_def", "find_struct_or_typedef_decl", 
    "branch_empty", "find_cast_decl_var", 
    "compare_nodes", "find_subblock", "find_subblocks", 
    "NodeVisitor", "ReverseSearcher"
]

class Placement:
    """
    Placement of a node within its parent. 
    
    Instance attributes:
    
    * *parent* .. reference to parent node (or None if node has no parent)
    * *attr*   .. attribute name within the parent where the node is found
    * *ndx*    .. index within the attr attribute that corresponds to the node
                None when the attr attribute is not indexable. 
                Also None when placement refers to whole attribute. 
    * *endndx* .. end index within the attr attribute when placement refers to 
                a range of nodes within a parent. None when placement 
                refers to a single node. 
    """
    def __init__(self, parent, attr, ndx=None, endndx=None):
        self.parent = parent
        self.attr = attr 
        self.ndx = ndx
        self.endndx = endndx
    
    def replace(self, node):
        """
        Replace the node(s) whose placement is given by self 
        with the given *node*. 
        
        If *node* is a list, splice elements in place of node(s). 
        """
        if self.ndx is None:
            # Parent's attribute is not indexable. 
            # Replace it with node. If node is a list, place it in attr.  
            setattr(self.parent, self.attr, node)
        else:
            # Parent's attribute is iterable. 
            b = getattr(self.parent, self.attr)
            # Get part before and after
            pre = b[:self.ndx]
            if self.endndx is not None:
                post = b[self.endndx:]
            else:
                post = b[self.ndx+1:]
            if isinstance(node, list):
                # Splice list
                setattr(self.parent, self.attr, pre+node+post)
            else:
                # Splice node
                setattr(self.parent, self.attr, pre+[node]+post)

    # REMOVED: splice_statement() -> replace()

    def branch(self):
        """
        Return the branch within which the node resides. 
        
        Returns attribute attr of parent. 
        """
        return getattr(self.parent, self.attr)

    # Returns the node where the placement points to
    def node(self):
        """
        Return the node or node list to which placement points. 
        """
        if self.ndx is None:
            # Whole attr
            return getattr(self.parent, self.attr)
        elif self.endndx is None:
            # Single entry within attr
            return getattr(self.parent, self.attr)[self.ndx]
        else:
            # Range within attr
            return getattr(self.parent, self.attr)[self.ndx:self.endndx]

    
class Children:
    """ 
    Iterates across children of a node. 
    Yields (child, placement) pairs. 
    """
    # Get all classes that are descendants of Node from pycparser.c_ast, 
    # Make a tuple of branch names for each of them
    # Make sure the order of branches stays the same
    branches = { 
        # For each class (node type)
        Cls: tuple(
            # Get all relevant attributes
            b for b in Cls.__slots__
            # Ignore 'coord' (source position) and '__weakref__' attributes. 
            # Also ignore attributes that do not contain child nodes (listed in 'attr_names' attribute). 
            if b in set(Cls.__slots__).difference(set(['coord', '__weakref__'])).difference(set(Cls.attr_names))
        )
        # Get all members of c_ast module from pycparser
        for name, Cls in c_ast.__dict__.items()
        # Pick only classes (instances of type) derived from Node, ignore Node itself
        if isinstance(Cls, type) and issubclass(Cls, c_ast.Node) and Cls is not c_ast.Node 
    }

    def __init__(self, node):
        self.parent = node

    def __iter__(self):
        # Go through all branches (attributes of a node) that contain child nodes. 
        for branch_name in self.branches[type(self.parent)]:
            # Get attribute (branch)
            branch = getattr(self.parent, branch_name)
            if branch is None:
                # If branch is None, there is nothing to do. 
                continue
            if not isinstance(branch, list):
                # If branch is not a list, yield it along with its placement. 
                yield branch, Placement(self.parent, branch_name)
            elif branch is not None:
                # Otherwise, iterate through list and return its members and their placements
                for ndx, child in enumerate(branch):
                    yield child, Placement(self.parent, branch_name, ndx)


# Hierarchical iterator
class Hierarchy:
    """
    Iterate though hierarchy starting at given *start* node. 
    Parameter *start* can be the start node or the placement 
    of the start node. 

    Yields tuples of the form (node, placement, history) 
    where history is the list of placements of node's ancestors. 
    The last history element is the placement of the yielded node. 

    When member functions matches(), first() or exists() are 
    invoked a checker or a target node with a wildcard can be
    specified to yield only a subset of available nodes.
    """
    def __init__(self, start):
        self.checker = None
        self.target_node = None
        self.wildcard = None
        if isinstance(start, Placement):
            # Start at node pointed to by placement
            self.root_placement = start
            self.root = start.node()
        else:
            # Start at given node, assume it has no placement
            self.root_placement = None
            self.root = start

    def check(self, node):
        """
        Returns True if *node* is to be yielded. 

        If there is a checker it is applied to node. 
        
        Else if there is a target_node it compares the node to 
        the target node using given wildcard. 
        
        If there is no checker or target_node, returns True. 
        """
        if self.checker:
            return self.checker(node)
        elif self.target_node is not None:
            return compare_nodes(node, self.target_node, self.wildcard)
        
    def __iter__(self):
        # Stack for implementing recursion
        stack = []
        
        # Check root node if placement was given
        if self.root_placement:
            # Have root placement
            # Start at root node
            node = self.root_placement.node()
            # Add placement to history
            history = [self.root_placement]
            # Check if root node is to be yielded
            if self.check(node):
                yield node, self.root_placement, history
        else:
            # No root placement, initial history is empty
            history = []
            # Start at given node
            node = self.root
        
        # Iterate through node's children
        c_iterator = iter(Children(node))
        while True:
            pop = False
            try:
                # Get child and its placement
                c, p = next(c_iterator)
                # Should child be yielded
                m = self.check(c)
                if m:
                    # Yield it (c), and its placement (p) 
                    # The last entry in history is the yielded node's placement
                    yield c, p, history + [p]
                # If child was not replaced (i.e. placement's node() still returns the child)
                # continue down hierarchy. If child was replaced we don't want to enter 
                # the replacement's hierarchy. 
                if c is p.node():
                    # Push current iterator on stack
                    stack.append(c_iterator)
                    # Append current node's placement to history
                    history.append(p)
                    # Iterate through children of c
                    c_iterator = iter(Children(c))
            except StopIteration:
                # next() raised an exception, no more children, pop stack
                pop = True
                
            # Need to pop stack
            if pop:
                if len(stack)>0:
                    # Pop the stack
                    c_iterator = stack.pop()
                    # Pop tail from history
                    history.pop()
                else:
                    # Stack empty, done
                    return
    
    def matches(self, checker=None, node=None, wildcard=None):
        """
        Returns an iterator that will use a *checker* function 
        or a target *node* comparison using a *wildcard* character 
        to select nodes that should be yielded. 
        
        If *checker* is given, *node* and *wildcard* are ignored. 
        """
        self.checker = checker
        self.target_node = node
        self.wildcard = wildcard
        return iter(self)

    def first(self, checker=None, node=None, wildcard=None):
        """
        Returns the first match based on a *checker* function 
        or a target *node* comparison using a *wildcard* character. 
        
        If *checker* is given, *node* and *wildcard* are ignored. 
        
        Returns tuple (node, placement, history). 
        If node is not found returns (None. None. None). 
        """
        self.checker = checker
        self.target_node = node
        self.wildcard = wildcard
        it = iter(self)
        try:
            return next(it)
        except StopIteration:
            return None, None, None

    # Return True if at least one match exists
    def exists(self, checker=None, node=None, wildcard=None):
        """
        Returns True if a node is found based on a *checker* function
        or a target *node* comparison using a *wildcard* character. 
        If node is not found, returns False. 
        """
        self.checker = checker
        self.target_node = node
        self.wildcard = wildcard
        it = iter(self)
        try:
            next(it)
            return True
        except StopIteration:
            return False

def func_def(ast, name):
    """
    Return definition of a function with given *name*. 

    Return None if function is not found. 
    """
    (func, _, _) = Hierarchy(ast).first(
        lambda node: isinstance(node, c_ast.FuncDef) and 
        node.decl.name==name
    )
    return func

def find_struct_or_typedef_decl(ast, name):
    """
    Find struct or typedef declaration in *ast* by *name*.  

    Return node and its placement. 
    """
    # Find structure declaration
    (struct, placement, _) = Hierarchy(ast).first(
        lambda node: isinstance(node, c_ast.Struct) and 
        node.name==name and
        node.decls is not None and
        len(node.decls)>0
    )

    # Not found? Try typedef. 
    if struct is None:
        (tdef, placement, _) = Hierarchy(ast).first(
            lambda node: isinstance(node, c_ast.TypeDecl) and 
            isinstance(node.type, c_ast.Struct) and 
            node.declname==name and
            node.type.decls is not None and
            len(node.type.decls)>0
        )
        struct = tdef.type
        placement = Placement(tdef, "type")

    return struct, placement

def branch_empty(node):
    """
    Is node an empty statement? 

    Returns True for
    * None
    * EmptyStatement
    * Compound with no block_items or block_items set to None
    """
    if node is None:
        return True

    if isinstance(node, c_ast.EmptyStatement):
        return True
    
    if (
        isinstance(node, c_ast.Compound) and (
            node.block_items is None or
            len(node.block_items)==0
        )
    ):
        return True

    return False

# TODO: check struct_type if it is not None
def find_cast_decl_var(ast, dest_type, input_var):
    """
    Find name of variable to which *input_var* is cast by 
    finding its declaration with initialization. 
    """
    node, placement, _ = Hierarchy(ast).first(
        lambda node: isinstance(node, c_ast.Decl) and
            isinstance(node.init, c_ast.Cast) and
            isinstance(node.init.expr, c_ast.ID) and 
            node.init.expr.name == input_var
    )
    if not node:
        return None
    else:
        return node.name

#- Compare two nodes, use wildcard to replace any subtree
def compare_nodes(n1, n2, wildcard=None):
    """
    Compare nodes *n1* and *n2*, use *wildcard* to replace any subtree. 

    Return True if nodes match. 
    """
    # If either node is an Id(wildcard), comparison is True
    if wildcard is not None:
        if isinstance(n1, c_ast.ID) and n1.name==wildcard:
            return True
        if isinstance(n2, c_ast.ID) and n2.name==wildcard:
            return True

    if type(n1) is not type(n2):
        return False
    
    for a in n1.attr_names:
        a1 = getattr(n1, a)
        a2 = getattr(n2, a)

        # Direct comparison of attributes
        if a1 != a2:
            return False

    # Compare children
    for (c1, _), (c2, _) in zip(Children(n1), Children(n2)):
        if not compare_nodes(c1, c2, wildcard):
            return False
    
    return True

def find_subblock(ast, block, wildcard=None):
    """ 
    Find first occurrence of *block* within *ast.
    Uses *wildcard* string for pattern matching.  
    """
    # Treat list as a sequence of blocks that needs to be found
    if not isinstance(block, list):
        # Search for whole block
        n, p, h = Hierarchy(ast).first(lambda node: compare_nodes(node, block, wildcard))	
        return p, h
    else:
        n, p, h = Hierarchy(ast).first(lambda node: compare_nodes(node, block[0], wildcard))	
        if n is None:
            return p, h
        
        # Parent is not an indexed entity
        if p.ndx is None:
            return None, None
        
        # Check if number of subentities in found block is enough to accomodate whole block
        br = p.branch()
        if p.ndx+len(block)>len(br):
            return None, None

        # Check remaining statements
        for ndx in range(1, len(block)):
            if not compare_nodes(br[p.ndx+ndx], block[ndx], wildcard):
                return None, None

        # We found a subblock
        p.endndx = p.ndx+len(block)

        return p, h

def find_subblocks(ast, block, wildcard=None):
    """
    Find all occurrences of *block* within *ast.
    Uses *wildcard* string for pattern matching.  
    """
    # Treat list as a sequence of blocks that needs to be found
    if not isinstance(block, list):
        # Search for whole block
        for n, p, h in Hierarchy(ast).matches(lambda node: compare_nodes(node, block, wildcard)): 
            yield p, h
    else:
        for n, p, h in Hierarchy(ast).matches(lambda node: compare_nodes(node, block[0], wildcard)): 
            if (
                n is not None and 
                p.ndx is not None
            ):
                # Check if number of subentities in found block is enough to accomodate whole block
                br = p.branch()
                if p.ndx+len(block)<=len(br):
                    # Check remaining statements
                    all_match = True
                    for ndx in range(1, len(block)):
                        if not compare_nodes(br[p.ndx+ndx], block[ndx], wildcard):
                            all_match = False
                            break

                    # We found a subblock
                    if all_match:
                        p.endndx = p.ndx+len(block)
                        yield p, h

class NodeVisitor:
    """ 
    Visit nodes using visitor methods. 
    If a visitor method is defined visiting does not continue. 
    with node's children unless you call visit_children() at the end 
    of the visitor method. 

    Derived classes should define methods named 
    visit_ClassName(self, node, placement)

    If you want to recurse into children, call visit_children() 
    at the end of your custom visitor. 

    Before the custom visitor is called generic_visit() is called on 
    a node. The default does nothing, but you can override it. 

    Overriding abort() makes it possible to abort the visiting 
    process by returning True. 

    The entry point is the __call__(self, arg1, arg2=None, arg3=None) 
    method. It can be called with 
    * (node) .. start at node, no initial placement known
    * (placement) .. start with given placement and the object it represents
    * (node, branch_name, ndx)  .. start with placement built from given args
    """
    _method_cache = None
    _strict = False

    
    def visit_dispatcher(self, node, placement):
        """
        Visit a *node* with given *placement*. 
        Get visitor method and invoke it. 
        If no visitor method is available, invoke visit_children(). 
        Also takes care of placement history list. 
        """
        # Add placement to history
        self.history.append(placement)

        # Call generic_visit()
        self.generic_visit(node, placement)

        # Create method cache if needed
        if self._method_cache is None:
            self._method_cache = {}

        # Get visitor method from cache
        visitor = self._method_cache.get(node.__class__.__name__, None)
        # or look it up as attribute and store it in cache
        if visitor is None:
            method = 'visit_' + node.__class__.__name__
            visitor = getattr(self, method, None)
            if visitor is None:
                if self._strict:
                    print(dump_c(node))
                    raise Exception(str(node.coord)+" : Unsupported node "+str(type(node)))
                else:
                    visitor = self.visit_children

            self._method_cache[node.__class__.__name__] = visitor

        # Call visitor method
        visitor(node, placement)

        # Pop placement
        self.history.pop()

    
    def abort(self):
        """ 
        Determine if we need to abort
        """
        return False

    def generic_visit(self, node, placement):
        """ 
        Called for every visited node before the visitor method. 
        """
        return

    def visit_children(self, node, placement):
        """
        Visit all children of a node
        Called if no visitor for node type ClassName is defined (named visit_ClassName)
        If you want full recursion call visit_children() at the end of your custom visitor
        Returns nothing
        """
        if node is not None:
            for child, child_placement in Children(node):
                if self.abort():
                    break
                if child is not None:
                    self.visit_dispatcher(child, child_placement)

    def __call__(self, obj, branch=None, ndx=None):
        self.history = []
        
        # Construct initial placement if at least two arguments are given
        if branch is not None:
            obj = Placement(obj, branch, ndx)

        if isinstance(obj, c_ast.Node):
            # Start with given node
            # Placement of initial node is unknown
            self.visit_dispatcher(obj, None)
        else:
            # Start with placement
            # Placement of initial node is given
            self.visit_dispatcher(obj.node(), obj)

class ReverseSearcher():
    """
    Searches for a given node in the history of a node
    (i.e. backwards in the tree). Calls *checker* on 
    each node to determine if the node fits the description. 
    
    Invoked by __call__(self, history). *history* is the placement 
    history including the placement of the start node as the last 
    entry. 

    If *checker* returns True, the node is found and 
    (node, placement, history) tuple is returned for the found node. 
    If node is not found (None, None, None) is returned. 
    """
    def __init__(self, checker):
        self.checker = checker

    def __call__(self, history):
        for ii in reversed(range(len(history))):
            h = history[ii]
            if h is None:
                break
            node = h.node()
            if self.checker(node):
                return (node, h, history[:ii+1])
        return None, None, None


