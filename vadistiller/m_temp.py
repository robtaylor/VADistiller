# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pycparser import c_ast
from . import astlib, transform, compiler
from .compiler import ccex, ccblk, dump_c
from .astlib import Hierarchy, Placement

class TempMixin:
    def process_temp(self, tag="temp"):
        """
        *tag* .. tag given to device temperature dependence file at load.  
        """
        if self.debug>0:
            print("Processing device temperature dependence")

        # Temp function
        ast = self.data["ast"][tag]
        temp_func = astlib.func_def(ast, self.cfg["temp_func"])
        if temp_func is None:
            raise Exception("Temp function not found")

        in_model_var = temp_func.decl.type.args.params[0].name
        in_ckt_var = temp_func.decl.type.args.params[1].name

        # Eliminate model and instance loops
        model_var = transform.eliminate_model_loop(temp_func, in_model_var)
        instance_var = transform.eliminate_instance_loop(temp_func, model_var)

        if self.debug>0:
            print("  Circuit pointer is", in_ckt_var)
            print("  Model pointer is", model_var)
            print("  Instance pointer is", instance_var)

        # Eliminate multiplier
        if instance_var is not None:
            self._mfactor_reduction(instance_var, temp_func)
        
        # Assume ignored parameters are not given, remove assignments to them
        transform.ignored_parameter_reduction(temp_func, self.data["iptab"], self.data["mptab"], instance_var, model_var)

        # Translate cp_getvar
        self._translate_getvar(temp_func, "const")
        
        # Process local declarations
        self._process_local_declarations(temp_func, "temp")
        
        # Translate ckt members to $simparam
        self._translate_ckt_simparam(temp_func, in_ckt_var, "const")

        # Remove assignments to non-existent fields
        transform.nonexistent_field_reduction(temp_func, self.cname["inst"], self.cname["mod"], instance_var, model_var)

        # Process ignored local variables
        self._ignore_locals("temp", temp_func)

        # Remove unused locals
        self._unused_locals("temp", temp_func)

        # Translate variables
        xlat = self._variable_translator()
        var_xlat = { model_var: "model", in_ckt_var: "circuit" }
        if instance_var is not None:
            var_xlat[instance_var] = "instance"
        transform.StructRefTranslator(var_xlat, xlat)(temp_func)

        # Translate output
        self._process_messages(temp_func)

        # Check if labels are reachable
        self._check_label_reachability(temp_func)

        if self.has_goto(temp_func):
            print(compiler.dump_c(temp_func))
            raise Exception("Unhandled goto found in temp function.")
        
        # Cleanup
        self._remove_labels(temp_func)
        self._cleanup_statements(temp_func)

        if self.cfg.get("output_preprocessed_code", False):
            print(compiler.dump_c(temp_func))
        