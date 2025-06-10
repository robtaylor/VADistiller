# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pprint import pprint 

class ToplevelMixin:
    def load_input_files(self):
        """
        Load files listed in cfg["input_files"]. 
        Apply tree patches from cfg["tree_patches"]. 
        """
        for tag, file in self.cfg["input_files"].items():
            if "tree_patches" in self.cfg:
                tpat = self.cfg["tree_patches"].get(tag, [])
            else:
                tpat = []
            
            self.load(file, tag, tree_patches=tpat)
        
    def convert_model(self):
        # Process definitions
        self.process_defs()

        # Load structures
        self.load_structs()

        # Process parameters
        self.process_parameters()

        # Map nams to Verilog-A
        self.map_names_to_verilog_a()

        # Setup function
        if "setup" in self.data["ast"]:
            self.process_setup()

        # Temp function
        if "temp" in self.data["ast"]:
            self.process_temp()
        
        # Load function
        self.process_load()

        # Noise function
        if "noise" in self.data["ast"]:
            self.process_noise()

        # Process local declarations in parameter getters/setters
        self._param_access_process_locals("mod")
        self._param_access_process_locals("inst")
        