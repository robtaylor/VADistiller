from pycparser import c_ast

from .astlib import *
from . import compiler, evaluate, transform

class TranslationMixin:
    def _variable_translator(self):
        """
        Prepare a variable translator dictionary. 

        The following keys are used:
        * ("circuit", field_name)  .. translation of ckt members
        gmin, tnom, temp, epsmin, and reltol
        * ("instance", field_name) .. translation of instance structure members
        * ("model", field_name)    .. translation of model structure members
        """
        xlat = {}
        
        # We are going to abuse C AST identifiers for Verilog-A function calls
        
        # Instance and model structure field entries
        for name, data in self.cname["inst"].items():
            # Get Verilog-A name, set up xlat
            xlat[("instance", name)] = data["vaname"]
        
        for name, data in self.cname["mod"].items():
            # Get Verilog-A name, set up xlat
            xlat[("model", name)] = data["vaname"]

        # Translators for constant parameters (TODO)
        # constant_instance_params, constant_model_params in config
        
        # Translate ckt members
        # Should be $simparam("gmin")+$simparam("gdev")
        # VACASK sets $simparam("gmin") to gmin+gdev and
        #             $simparam("gdev") to gdev
        # so $simparam("gmin") will be fine
        xlat[("circuit", "CKTgmin")] = '$simparam("gmin")'
        # CKTnomTemp is in K, but Verilog-A $simparam("tnom") is in degrees Celsius
        xlat[("circuit", "CKTnomTemp")] = '($simparam("tnom")+273.15)'
        # CKTtemp and $temperature are both in K
        xlat[("circuit", "CKTtemp")] = '$temperature'
        # NGSpice epsmin and reltol options
        xlat[("circuit", "CKTepsmin")] = '$simparam("CKTepsmin", 1e-28)'
        xlat[("circuit", "CKTreltol")] = '$simparam("reltol", 1e-9)'
        
        return xlat

    def _cleanup_statements(self, ast):
        """
        Clean up function body before translation. 
        """
        # Remove declarations other that int, double
        transform.remove_non_va_declarations(ast)

        # Compact blocks
        transform.compact(ast)

        # Remove (goto) labels
        for node, placement, _ in Hierarchy(ast).matches(
            lambda node: isinstance(node, c_ast.Label)
        ):
            placement.replace(node.stmt)
        
        # Remove return OK at the end of body
        if (
            isinstance(ast, c_ast.FuncDef) and
            isinstance(ast.body, c_ast.Compound) and
            isinstance(ast.body.block_items[-1], c_ast.Return) and
            isinstance(ast.body.block_items[-1].expr, c_ast.Constant) and
            ast.body.block_items[-1].expr.type=="int" and
            evaluate.eval_const(ast.body.block_items[-1].expr) == self.code2pflag["OK"]
        ): 
            ast.body.block_items[-1] = c_ast.EmptyStatement()

        # Remaining returns should get converted into messages, like $abort(). 
        # If anything remains, a panic will happen and the user will have to 
        # clean up manually. 

        # Remove statements that are casts to (void)
        pat = compiler.ccex("(void)_")
        for _, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            if isinstance(placement.parent, c_ast.Compound):
                placement.replace(c_ast.EmptyStatement())

        # Compact blocks
        transform.compact(ast)

    def _translate_getvar(self, ast):
        """
        Translate calls to cp_getvar()

        Find 
        if (!cp_getvar(name, _, &var, _)) var = default;
        Translate to 
        var = $simparam(name, default);

        Record all observed cp_ variables and their defaults 
        in data["cp_vars"]. 
        """
        pat = compiler.ccblk("if (!cp_getvar(_, _, &_, _)) _;")
        while True:
            placement, _ = find_subblock(ast, pat, wildcard="_")
            if placement is None:
                break

            node = placement.node()
            
            # func call
            fcall = node.cond.expr
            
            # Constant param name
            param_name = fcall.args.exprs[0]
            
            # Variable ID
            var = fcall.args.exprs[2].expr
            
            # Default expression
            if isinstance(node.iftrue, c_ast.Compound):
                stmt = node.iftrue.block_items[0]
            else:
                stmt = node.iftrue
            dfl = stmt.rvalue

            # Translate to $simparam
            varname = var.name
            simpar = self.cfg["cp_var_translate"][varname]

            # Abuse C AST for $simparam()
            placement.replace(
                c_ast.Assignment("=", var, 
                    c_ast.FuncCall(
                        c_ast.ID("$simparam"), 
                        c_ast.ExprList([
                            c_ast.Constant("string", '"'+simpar+'"'), dfl
                        ])
                    )
                )
            )

            # Add to list of observed cp_ variables 
            self.data["cp_vars"][varname] = dfl

    def _translate_ckt_simparam(self, ast, ckt_var):
        """
        Translate ckt structure members to $simparam calls. 

        The name of the ckt structure variable is given by *ckt_var*. 

        Records all observed structure field names in data["ckt_members"]. 
        """
        xlat = {}
        
        # We are going to abuse C AST identifiers for Verilog-A function calls
        for member, xl in self.cfg["ckt_member_translate"].items():
            xlat[("circuit", member)] = xl
        
        xl = transform.StructRefTranslator(
            { ckt_var: "circuit" }, 
            xlat
        )
        xl(ast)

        for _, member in xl.encountered:
            self.data["ckt_members"].add(member)

    def _translate_inputs(self, ast, ckt_var, instance_var):
        """
        Translate input statements into V(a,b) and V(a). 

        *ckt_var* is the circuit structure variable. 

        *instance_var* is the instance structure variable. 
        """
        # Find input statements, use pattern with wildcards
        # node - node
        pat = compiler.ccex(
            "(*("+ckt_var+"->CKTrhsOld + "+instance_var+"->_)) - (*("+
            ckt_var+"->CKTrhsOld + "+instance_var+"->_))"
        )
        for node, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            n1 = self.data["node_field_to_va"][node.left.expr.right.field.name]
            n2 = self.data["node_field_to_va"][node.right.expr.right.field.name]
            # Create function call V(a, b) with identifiers a and b 
            placement.replace(
                c_ast.FuncCall(c_ast.ID("V"), c_ast.ExprList([c_ast.ID(n1), c_ast.ID(n2)]))
            )

        # node
        pat = compiler.ccex(
            "(*("+ckt_var+"->CKTrhsOld + "+instance_var+"->_))"
        )
        for node, placement, _ in Hierarchy(ast).matches(node=pat, wildcard="_"):
            n = self.data["node_field_to_va"][node.expr.right.field.name]
            # Create function call V(a) with identifier a 
            placement.replace(
                c_ast.FuncCall(c_ast.ID("V"), c_ast.ExprList([c_ast.ID(n)]))
            )

