# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from pprint import pprint 
import sys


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

        if self.cfg.get("stop_after_preprocessing", "")=="defs":
            print("Stopping")
            sys.exit(0)

        # Load structures
        self.load_structs()

        if self.cfg.get("stop_after_preprocessing", "")=="structs":
            print("Stopping")
            sys.exit(0)

        # Process parameters
        self.process_parameters()

        if self.cfg.get("stop_after_preprocessing", "")=="params":
            print("Stopping")
            sys.exit(0)

        # Map nams to Verilog-A
        self.map_names_to_verilog_a()

        if self.cfg.get("stop_after_preprocessing", "")=="mapping":
            print("Stopping")
            sys.exit(0)

        # Setup function
        if "setup" in self.data["ast"]:
            self.process_setup()

            if self.cfg.get("stop_after_preprocessing", "")=="setup":
                print("Stopping")
                sys.exit(0)

        # Temp function
        if "temp" in self.data["ast"]:
            self.process_temp()

            if self.cfg.get("stop_after_preprocessing", "")=="temp":
                print("Stopping")
                sys.exit(0)
        
        # Load function
        if "load" in self.data["ast"]:
            self.process_load()

            if self.cfg.get("stop_after_preprocessing", "")=="load":
                print("Stopping")
                sys.exit(0)

        # Noise function
        if "noise" in self.data["ast"]:
            self.process_noise()

            if self.cfg.get("stop_after_preprocessing", "")=="noise":
                print("Stopping")
                sys.exit(0)

        # Process local declarations in parameter getters/setters
        self._param_access_process_locals("mod")
        self._param_access_process_locals("inst")
        