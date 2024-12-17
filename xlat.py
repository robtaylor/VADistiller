# Main converter entry point
# Iterates through devices in *what* and for each entry
# * makes a copy of xlat_cfg.config
# * updates it with xlat_<device>.config
# * if a pickled distiller is available, loads it
# * else calls xlat_<device>.prepare() and pickles the distiller object
# * calls xlat_<device>.convert()
# * if xlat_<device>.validation exists
#   * makes a copy of xlat_cfg.validation
#   * updates it with xlat_<device>.validation
#   * sets validation directory to validate_<device>
#   * creates a validator and validates the model

import importlib, copy, pickle

from vadistiller.distiller import VADistiller
from vadistiller.validate.validator import Validator

# List of devices to process
what = [
    "r", 
    "c", 
    "l", 
]

common = importlib.import_module("xlat_cfg")

for dev in what: 
    print("Converting:", dev)
    mod = importlib.import_module("xlat_"+dev)
    
    # Prepare configuration
    config = copy.deepcopy(common.config)
    config.update(mod.config)

    # Create distiller
    if common.develop:
        pck = "xlat_"+dev+".pck"
        try:
            # Try loading pickled distiller
            with open(pck, "rb") as f:
                dstl = pickle.load(f)
        except:
            dstl = None
    else:
        dstl = None
    
    if dstl is None:
        # Create a new one
        dstl = VADistiller(config, debug=1)

        # Prepare distiller
        mod.prepare(dstl, config)
    
        if common.develop:
            # Pickle it for later use (so we can skip parsing)
            with open(pck, "wb") as f:
                pickle.dump(dstl, f)
    
    # Do the conversion
    mod.convert(dstl, config)

    # Output
    if dstl.debug>0:
        txt = dstl.va_output()
        print("\n")
        print(txt)

    # Validate, if validation information is available
    if not common.skip_validation and hasattr(mod, "validation"):
        validation = copy.deepcopy(common.validation)
        validation.update(mod.validation)
        validation["workdir"] = "validate_"+dev
        val = Validator(validation, dstl, debug=dstl.debug)
        retval = val()
        if retval:
            print("Validation of", dev, "OK")
        else:
            raise Exception("Validation of", dev, "FAILED")
