# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Main converter entry point
# Iterates through devices in *common.what* and for each entry
# * makes a copy of xlat_cfg.config
# * updates it with xlat_<device>.config
# * if a pickled distiller is available, loads it
# * else calls dstl.load_input_files() and pickles the distiller object
# * calls xlat_<device>.customize()
# * calls dstl.convert_model()
# * if xlat_<device>.validation exists
#   * makes a copy of xlat_cfg.validation
#   * updates it with xlat_<device>.validation
#   * sets validation directory to validate_<device>
#   * creates a validator and validates the model

import importlib, copy, pickle

from vadistiller.distiller import VADistiller
from vadistiller.validate.validator import Validator

import sys

common = importlib.import_module("xlat_cfg")

# If an argument is specified it is the name of the device to convert
if len(sys.argv)>1:
    what = [ sys.argv[1] ]
else:
    what = common.what

for dev in what: 
    print("Processing", dev)
    # Get device-specific configuration
    mod = importlib.import_module("xlat_"+dev)

    # Prepare converter configuration
    config = copy.deepcopy(common.config)
    config.update(mod.config)

    # Convert
    
    # Can we skip model conversion? 
    can_skip_conversion = False
    
    # Create distiller
    if common.develop:
        pck = "xlat_"+dev+".pck"
        try:
            # Try loading pickled distiller
            with open(pck, "rb") as f:
                dstl = pickle.load(f)
            # Replace config with our own - may cause inconsistencies
            dstl.cfg = config
            can_skip_conversion = True
            print("Loaded pickled distiller state from", pck)
        except:
            dstl = None
    else:
        dstl = None
    
    if dstl is None:
        # Create a new one
        print("Creating a new distiller")
        dstl = VADistiller(config, debug=common.converter_debug)

        # Load files
        dstl.load_input_files()

        if common.develop:
            # Pickle it for later use (so we can skip parsing)
            with open(pck, "wb") as f:
                pickle.dump(dstl, f)
    
    if can_skip_conversion and common.skip_conversion:
        print("Skipping model conversion")
    else:
        print("Converting:", dev)
        
        # Do customizations
        if hasattr(mod, "customize"):
            mod.customize(dstl, config)
        
        # Do the conversion
        dstl.convert_model()

        # Post-conversion customization
        if hasattr(mod, "customize_post"):
            mod.customize_post(dstl, config)

        # Output
        if dstl.debug>0:
            txt = dstl.va_output()
            print("\n")
            print(txt)

    # Validate, if validation information is available
    if common.skip_validation:
        print("Skipping validation")
    else:
        if not hasattr(mod, "validation"):
            print("Validation setup missing")
        else:
            print("Validation started")
            validation = copy.deepcopy(common.validation)
            validation.update(mod.validation)
            validation["workdir"] = "validate_"+dev
            val = Validator(validation, config, debug=common.validator_debug)
            retval = val()
            if retval:
                print("Validation of", dev, "OK")
            else:
                raise Exception("Validation of "+dev+" FAILED")
    