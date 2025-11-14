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

import importlib, copy, pickle, os, pprint

from vadistiller.distiller import VADistiller
from vadistiller.validate.validator import Validator

import sys

common = importlib.import_module("xlat_cfg")

# Collect all arguments starting with '-'
option_mode = True
cmdline_validation_only = False
cmdline_conversion_only = False
cmdline_force_full_conversion = False
request_help = False
what = []
do_variants = list(common.variants.keys())
stop_after_step = None
ndx = 1
while ndx<len(sys.argv):
    a = sys.argv[ndx]
    if option_mode and a[0]!='-': 
        # Exit option mode
        option_mode = False
    if option_mode:
        # Handle options
        if a=="-v":
            # Validate only
            cmdline_validation_only = True
        elif a=="-c":
            # Convert only
            cmdline_conversion_only = True 
        elif a=="-h":
            # Help
            request_help = True
        elif a=="-f":
            # Force full conversion 
            cmdline_force_full_conversion = True
        elif a=="-o":
            # Output variant
            ndx += 1
            if len(sys.argv)<=ndx:
                print("Option -o requires a variant name.")
                sys.exit(1)
            do_variants = [ sys.argv[ndx] ]
        elif a=="-s":
            # Stop after
            ndx +=1
            if len(sys.argv)<=ndx:
                print("Option -s requires a conversion step name.")
                sys.exit(1)
            stop_after_step = sys.argv[ndx]
        else:
            print("Unknown option:", a, "\n")
            request_help = True

    else:
        # Handle device names
        what.append(a)
    
    ndx += 1

if cmdline_conversion_only and cmdline_validation_only:
    print("Nothing to do.")
    sys.exit(0)

if request_help:
    print("""Usage: python3 xlat.py [options] device1 device2 ...

Available options:
  -f           .. force full conversion (ignore pickled converter)
  -c           .. convert only
  -v           .. validate only
  -o <variant> .. output variant (default, sn, full)
                  outputs all variants, if not given
  -s <step>    .. stop after preprocessing step <step>. Possible values: 
                    pre, defs, structs, params, mapping, setup, temp, load, 
                    noise, post, valprep
                  Enables dumping of preprocessed C code after each step. 
                  
  -h           .. print help
""")
    sys.exit(0)

# If no devices are specified, convert all
if len(what)==0:
    what = common.what

dfl_config = common.variants["default"]["config"]
for variant in do_variants:
    if variant not in common.variants:
        print("Unknown model variant:", variant)
        sys.exit(1)

    # Get variant data
    vdata = common.variants[variant]

    for dev in what: 
        print("Processing", dev, "variant", variant)
        pprint.pprint(vdata["config"])

        # Get device-specific configuration
        mod = importlib.import_module("xlat_"+dev)
        
        # Reload it in case it changed
        importlib.reload(mod)
        
        # Prepare converter configuration
        config = copy.deepcopy(common.config)
        
        # Update with device-specific config
        variant_settings = vdata["config"]
        config["model_variant"] = variant
        config.update(mod.config(**variant_settings))

        # Add variant settings
        config.update(variant_settings)

        # Stop after
        if stop_after_step is not None:
            config["stop_after_preprocessing"] = stop_after_step
            config["output_preprocessed_code"] = True
        

        # Do we build this model. Check if it differs from default
        # in variant flags that are not irrelevant
        ign_flags = config.get("irrelevant_variant_flags", set())
        if variant=="default":
            # Default variant is always built
            can_skip = False
        else:
            # Other variants are built if they differ from default
            can_skip = True
            for name, val in dfl_config.items():
                if name in ign_flags:
                    continue
                if config[name]!=dfl_config[name]:
                    can_skip = False
                    break
        
        if can_skip:
            print("Model variant", variant, "does not differ from default variant")
            print("Skipping variant creation")
            continue

        # Suffix output directories with variant suffix
        config["output_directories"] = [
            os.path.join(d, vdata["dir_suffix"]) if len(vdata["dir_suffix"])>0 else d
            for d in config["output_directories"]
        ]

        # Convert
        
        # Can we skip model conversion? 
        can_skip_conversion = False
        
        # Create distiller
        pck = "xlat_"+dev+"_"+variant+".pck"
        if not cmdline_force_full_conversion:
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

            # Pickle it for later use (so we can skip parsing)
            with open(pck, "wb") as f:
                pickle.dump(dstl, f)
        
        if can_skip_conversion and cmdline_validation_only:
            print("Skipping model conversion")
        else:
            print("Converting:", dev)
            
            # Do customizations
            if hasattr(mod, "customize"):
                mod.customize(dstl, config)

                if dstl.cfg.get("stop_after_preprocessing", "")=="pre":
                    print("Stopping")
                    sys.exit(0)

            # Do the conversion
            dstl.convert_model()

            # Post-conversion customization
            if hasattr(mod, "customize_post"):
                mod.customize_post(dstl, config)

                if dstl.cfg.get("stop_after_preprocessing", "")=="post":
                    print("Stopping")
                    sys.exit(0)

            # Output
            if dstl.debug>0:
                txt = dstl.va_output()
                print("\n")
                print(txt)

            print("Variant", variant, "of model", dev, "built")

        # Validate, if validation information is available
        if cmdline_conversion_only:
            print("Skipping validation")
        else:
            if not hasattr(mod, "validation"):
                print("Validation setup missing")
            else:
                print("Validation started")
                validation = copy.deepcopy(common.validation)
                validation.update(mod.validation)
                validation["workdir"] = "validate_"+dev+"_"+variant
                val = Validator(validation, config, debug=common.validator_debug)
                retval = val()
                if retval:
                    print("Validation of", dev, "variant", variant, "OK")
                else:
                    raise Exception("Validation of "+dev+" variant "+variant+" FAILED")

                # Print stats collected by validator
                if "model_data_size" in val.data["stats"]:
                    print("Model structure size:   ", val.data["stats"]["model_data_size"], "bytes")
                if "instance_data_size" in val.data["stats"]:
                    print("Instance structure size:", val.data["stats"]["instance_data_size"], "bytes")
        
        l = sum([ l for _, l in dstl.data["source_length"].items() ])
        if l>0:
            print("Sources length:         ", l, "lines")
        if "va_size" in dstl.data["stats"]:
            print("Verilog-A code length:  ", dstl.data["stats"]["va_size"], "lines")