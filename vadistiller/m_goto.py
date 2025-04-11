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
