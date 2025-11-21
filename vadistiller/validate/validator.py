# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import os, shutil, subprocess, textwrap, re, sys
import numpy as np

from .rawfile import rawread


class Validator:
    """
    Model validator. 

    Constructor arguments:
    * *config* .. validation config 
    * *dstlcfg* .. distiller config
    * *debug* .. if >0 prints debug messages
    * *forceplot* .. True forces plotting of all comparisons

    Validation config is a dictionary with the following entries:
    * compiler .. path to the OpenVAF compiler
    * compiler_options .. a list of options passed to the compiler
    * workdir .. name of the subdirectory where validation will be performed. 
    * vacask .. path to VACASK for dumping compiled model information
      If VACASK is not found, this step is skipped. 
      All accurrences of $(VACASK) in validation command lines will be replaced 
      with this path. 
    * directory .. path to the directory where validation workdir will be created.. 
    * cleanup .. if True the validation directory will be erased
      after validation
    * ngspice .. path to Ngspice simulator, vresion pre-44 or newer 
      (will replace $(NGSPICE) in validation command lines)
    * files .. a dictionary with file name as key and file content for value
    * run .. a list of lists, each list specifying the command line of one 
      simulator invocation
    * reltol .. relative comparison tolerance
    * check .. a list of dictionaries with the following entries:
      * file1 .. (first raw file name, plot index, optional scale)
      * file2 .. (second raw file name, plot index, optional scale)
      * interpolate .. optional flag indicating the first vector should be interpolated 
        to the scale of the second vector
      * skip .. optional integer that drops the first skip points in all vectors. 
        Useful for comparing UIC transients. 
      * trivial_allowed .. when False any trivial vector (constant zero vector) 
        causes a validation failure. If omitted, assumed False. 
      * vectors .. a list of tuples with the following entries: 
        * vector name (first file)
        * vector name (second file)
        * absolute tolerance used in comparison
        * optional settings given in a dictionary with following keys
          * reltol .. overrides common reltol
          * tolref .. tolerance reference, point or global
          * dtw .. use dynamic time warp for comparison
    """
    def __init__(self, config, dstlcfg, debug=0):
        self.cfg = config
        self.dstlcfg = dstlcfg
        self.debug = debug
        self.data = { "stats": {} }

        self.filenames = set()
        self.result = {}

    def _prepare(self):
        """
        Prepare a directory for validation. 
        * Create directory config["workdir"]. 
        * If config["overwrite"] is set, clear its content. 
        * Copy .va file to directory
        * Compile it with OpenVAF. 

        Return True on success. 
        """
        if self.debug>0:
            print("Preparing for validation")

        self.wd = os.path.join(self.cfg["directory"], self.cfg["workdir"])
        
        # Check if it exists
        if os.path.exists(self.wd):
            if not os.path.isdir(self.wd):
                # Exists and is not a directory
                if self.debug>0:
                    print("  Validation directory is a file. Validation failed.")
                return False
            else:
                # Exists and is a directory, remove it
                shutil.rmtree(self.wd, ignore_errors=True)
        
        # Does not exists now for sure, create it
        os.makedirs(self.wd)
        
        # Copy file to workdir
        if self.debug>0:
            print("Copying model")
        # Take the first destination directory and copy the model from there
        src = os.path.join(self.dstlcfg["output_directories"][0], self.dstlcfg["va_file"])
        if not os.path.isfile(src):
            raise Exception("No model dumped by distiller.")
        shutil.copy(src, self.wd)
        
        # Get current dir, enter workdir
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        # Build
        if self.debug>0:
            print("Building model")
        cmdline = (
            [ self.cfg["compiler"], "--allow", "variant_const_simparam" ] + 
              self.cfg.get("compiler_options", []) + 
            [ self.dstlcfg["va_file"] ]
        )
        try:
            subprocess.run(cmdline, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
        except subprocess.CalledProcessError as e:
            print("Verilog-A compiler error.")
            print(textwrap.indent(e.stdout.decode("utf-8"), " "*5))
            os.chdir(cwd)
            return False

        # Look for VACASK
        if self.cfg["vacask"] is not None and os.path.exists(self.cfg["vacask"]):
            if self.debug>0:
                print("Dumping model information with VACASK.")

            # Build VACASK file
            vfile = "vacask_"+self.dstlcfg["va_file"]+".sim"

            # Get osdi file name
            osdi = self.dstlcfg["va_file"][:-2]+"osdi"
            with open(vfile, "wt", encoding="utf-8") as vf:
                vf.write("Compiled file information dumper for "+self.dstlcfg["va_file"]+"\n")
                vf.write("load \""+osdi+"\"\n")
                vf.write("// dummy element\n")
                vf.write("model vsource vsource\n")
                vf.write("v1 (1 0) vsource dc=0\n")
                vf.write("control\n")
                vf.write("  print device(\""+self.dstlcfg["va_module"]+"\")\n")
                vf.write("endc\n")

            # Run VACASK
            cmdline = [ self.cfg["vacask"], vfile ]
            ret = subprocess.run(cmdline, capture_output=True, check=True)
            out = ret.stdout.decode("utf-8")
            err = ret.stderr.decode("utf-8")
            print(out)
            print(err)

            # Find model and instance structure size
            match = re.search(r"Model structure size\s*:\s*(\d+)\s*bytes", out)
            if match:
                number = int(match.group(1))
                self.data["stats"]["model_data_size"] = number

            match = re.search(r"Instance structure size\s*:\s*(\d+)\s*bytes", out)
            if match:
                number = int(match.group(1))
                self.data["stats"]["instance_data_size"] = number

        # Exit directory
        retval = os.getcwd()
        os.chdir(cwd)

        return True

    def _clean_files(self):
        """
        Remove old output files. 
        Ignore files that do not exist. 
        """
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        self.filenames = set()
        for pair in self.cfg["check"]:
            f1 = pair["file1"][0]
            f2 = pair["file2"][0]

            self.filenames.add(f1)
            self.filenames.add(f2)

        if self.debug>0:
            print("Removing old results")

        for file in self.filenames:
            if self.debug>0:
                print("  ", file)
            try:
                os.remove(file)
            except FileNotFoundError: 
                pass
            
        os.chdir(cwd)

        return True

    def _simulate(self):
        """
        Dump files, run simulations. 
        """
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        if self.debug>0:
            print("Dumping files:")

        for name, txt in self.cfg["files"].items():
            if self.debug>0:
                print("  ", name)
            with open(name, "w") as f:
                f.write(txt.lstrip())
        
        if self.debug>0:
            print("Running:")

        for cmdline in self.cfg["run"]:
            # Replace $(NGSPICE) in cmdline with cfg["ngspice"]
            cmdline = [s.replace("$(NGSPICE)", self.cfg["ngspice"]) for s in cmdline]

            # Replace $(VACASK) in cmdline with cfg["vacask"]
            cmdline = [s.replace("$(VACASK)", self.cfg["vacask"]) for s in cmdline]

            if self.debug>0:
                print("  ", " ".join(cmdline))
            try:
                # ret = subprocess.run(cmdline, capture_output=True, check=True)
                ret = subprocess.run(cmdline, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)
                if self.debug>1:
                    print(textwrap.indent(ret.stdout.decode("utf-8"), " "*5))
                pass
            except subprocess.CalledProcessError as e:
                print("     Simulation failed.")
                print(textwrap.indent(e.stdout.decode("utf-8"), " "*5))
                os.chdir(cwd)
                return False

        os.chdir(cwd)
        return True
    
    def _collect(self):
        """
        Collect results. 
        """
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        self.result = {}

        if self.debug>0:
            print("Collecting results:")

        for file in self.filenames:
            try:
                self.result[file] = rawread(file)
                if self.debug>0:
                    print("  ", file)
            except:
                if self.debug>0:
                    print("  failed to load", file )
                raise
        
        os.chdir(cwd)
        return True
    
    def _common_scale(self, s1, s2):
        """
        Returns a common scale from s1 and s2. 

        First determines the intersection of both scales. 

        Then merges the points of both scales within the intersection. 

        Returns None if there is no common scale interval. 
        """
        if s1[0]<s2[0]:
            low = s2[0]
        else:
            low = s1[0]
        if s1[-1]>s2[-1]:
            hi = s2[-1]
        else:
            hi = s1[-1]
        
        # Filter points
        s1x = s1[np.where((s1>=low)&(s1<=hi))[0]]
        s2x = s2[np.where((s2>=low)&(s2<=hi))[0]]

        if s1x.shape[0]==0 or s2x.shape[0]==0:
            return None

        # Merge
        return np.union1d(s1x, s2x)
        
    def _compare(self):
        """
        Compare results.  
        """
        cwd = os.getcwd()
        os.chdir(self.wd)

        if self.debug>0:
            print("Verifying")

        reltol = self.cfg["reltol"]

        # Go through all file pairs
        for pair in self.cfg["check"]:

            fn1, n1 = pair["file1"][:2]
            fn2, n2 = pair["file2"][:2]
            vecs = pair["vectors"]

            if self.debug>0:
                print("  Comparing", fn1, "and", fn2)
            # Prepare groups of vectors
            if fn1 not in self.result:
                if self.debug>0:
                    print("  file not found:", fn1)
                os.chdir(cwd)
                return False
                
            f1 = self.result[fn1].get(n1)

            if fn2 not in self.result:
                if self.debug>0:
                    print("  file not found:", fn2)
                os.chdir(cwd)
                return False
                
            f2 = self.result[fn2].get(n2)

            # Assume skip 0, if not given
            skip1 = pair.get("skip", 0)
            skip2 = pair.get("skip", 0)

            # Get scales, if available
            have_scale = False
            if len(pair["file1"])>2 and len(pair["file2"])>2:
                # Get scale names
                have_scale = True
                sn1 = pair["file1"][2]
                sn2 = pair["file2"][2]
                
                if sn1 not in f1.names:
                    if self.debug>0:
                        print("  scale", sn1, "not found in", fn1)
                    os.chdir(cwd)
                    return False
                
                # Use only real part of scale
                s1 = np.real(f1[sn1])

                if sn2 not in f2.names:
                    if self.debug>0:
                        print("  scale", sn2, "not found in", fn2)
                    os.chdir(cwd)
                    return False
                
                # Use only real part of scale
                s2 = np.real(f2[sn2])

                # Apply skip
                if s1.shape[0]<=skip1:
                    print("  first scale has no points after skipping initial points")
                    os.chdir(cwd)
                    return False
                if s2.shape[0]<=skip1:
                    print("  second scale has no points after skipping initial points")
                    os.chdir(cwd)
                    return False
                s1 = s1[skip1:]
                s2 = s2[skip2:]
                
                # Construct common scale
                s = self._common_scale(s1, s2)
                if s is None:
                    print("  cannot construct common scale")
                    os.chdir(cwd)
                    return False
                
            else:
                # Scale vector must be given for both plots, but is not
                # No commomn scale
                s = None
            
            # Go through all vectors
            for vspec in vecs:
                # Vector names
                vn1 = vspec[0]
                vn2 = vspec[1]

                # Tolerance
                abstol = vspec[2]

                # Extract auxiliary data
                aux_data = {} if len(vspec)==3 else vspec[3]
                
                # Tolerance reference mode (point or global), default is point
                refcomp = aux_data.get("tolref", "point")

                # Vectors
                if self.debug>0:
                    print("    ", vn1, "..", vn2, ": ", end="")

                if vn1 not in f1.names:
                    if self.debug>0:
                        print("vector", vn1, "not found in", fn1)
                    os.chdir(cwd)
                    return False
                
                v1 = f1[vn1]

                if vn2 not in f2.names:
                    if self.debug>0:
                        print("vector", vn2, "not found in", fn2)
                    os.chdir(cwd)
                    return False
                
                v2 = f2[vn2]

                # Scale points were skipped before
                # Skip vector points
                v1 = v1[skip1:]
                v2 = v2[skip2:]

                if pair.get("trivial_allowed", False)==False:
                    # Trivial vectors are an error
                    if (v1==0).all():
                        if self.debug>0:
                            print("first vector", vn1, "is trivial")
                        os.chdir(cwd)
                        return False
                    if (v2==0).all():
                        if self.debug>0:
                            print("second vector", vn2, "is trivial")
                        os.chdir(cwd)
                        return False

                if s is None:
                    # No interpolation, check vector length
                    if not (v1.shape == v2.shape):
                        if self.debug>0:
                            print("vector sizes do not match.")
                        os.chdir(cwd)
                        return False
                    
                    # Construct artificial scale
                    s1 = np.arange(v1.shape[0])
                    s2 = np.arange(v2.shape[0])
                    s = np.arange(v1.shape[0])
                    v1i = v1
                    v2i = v2
                else:
                    # Interpolate
                    v1i = np.interp(s, s1, v1)
                    v2i = np.interp(s, s2, v2)
                
                # Compare components
                if aux_data.get("dtw", False):
                    # Dynamic time warping, import dtwsub on demand
                    from . import dtwsub
                    t1w, t2w, i1, if2 = dtwsub.subpixel_dtw(s, v1i, v2i)

                    # alignment = dtw.dtw(
                    #     v1i, v2i, 
                    #     window_type="sakoechiba", window_args={"window_size": 20}
                    # )
                    # i1 = alignment.index1
                    # i2 = alignment.index2
                    # Maximal scale shift along path
                    dt = np.abs(t1w-t2w).max()
                    # Values to compare
                    a1 = np.interp(t1w, s, v1i)
                    a2 = np.interp(t2w, s, v2i)
                    
                    # import matplotlib.pyplot as plt 
                    # plt.subplot(4,1,1)
                    # plt.plot(t1w, t1w-t2w)
                    # plt.subplot(4,1,2)
                    # plt.plot(t1w, a1)
                    # plt.plot(t2w, a2)
                    # plt.plot(s, v1i, marker='.')
                    # plt.plot(s, v2i, marker='.')
                    # plt.subplot(4,1,3)
                    # plt.plot(t1w, np.abs(a1-a2))
                    # plt.subplot(4,1,4)
                    # plt.plot(t1w, a1, marker='.')
                    # plt.plot(t2w, a2, marker='.')
                    # plt.show()
                else:
                    # No time warping
                    i1 = np.arange(s.shape[0])
                    if2 = np.arange(s.shape[0])
                    dt = 0.0
                    # Values to compare
                    a1 = np.abs(v1i)
                    a2 = np.abs(v2i)
                
                # Delta along path
                delta = a1-a2
                    
                # Tolerance reference
                if refcomp=="point":
                    # Pointwise reference
                    tolref = np.where(a1>a2, a1, a2)
                else:
                    # Global reference
                    tolref = max(a1.max(), a2.max())*np.ones(a1.shape[0])
                
                # Tolerance, bound below by absolute tolerance
                reltol1 = aux_data.get("reltol", reltol)
                a = tolref * reltol1
                tol = np.where(a>abstol, a, abstol)
                
                # Absolute difference
                abs_delta = np.abs(delta)
                # Absolute difference wrt tolerance
                abs_delta_tol = np.abs(delta/tol)
                # Maximal absolute difeference wrt tolerance
                max_delta_tol = abs_delta_tol.max()
                
                # Indices where abs(delta/tol) is maximal
                ndxs = np.where(abs_delta_tol==max_delta_tol)[0] 

                # Indices of maximal difference in v1i, v2i
                pos1 = ndxs[0]
                pos2 = ndxs[0]

                # pos1, pos2 of maximal difference is not the same when DTW is used
                if aux_data.get("dtw", False):
                    pos1 = i1[pos1]
                    pos2 = if2[pos2]
                
                # If abs(delta)>abstol at any of these indices, report details
                if (abs_delta[ndxs]>=abstol).any():
                    pos = ndxs[0]
                    print(
                        " max delta/tol= {:.2e}".format(max_delta_tol), 
                        "ndx={:d}/{:f}".format(pos1, pos2), 
                        end=""
                    )
                    if have_scale:
                        # pos2 may be fractional
                        sp2 = np.interp(pos2, np.arange(s.shape[0]), s)
                        print(" scl={:e}/{:e}".format(s[pos1], sp2), end="")
                    
                    if aux_data.get("dtw", False):
                        print(" dscl={:e}".format(dt), end="")

                # Check 
                do_plot = self.cfg.get("forceplot", False)
                passed = False
                if (abs_delta<=tol).all():
                    passed = True
                    if self.debug>0:
                        print(" OK")
                else:
                    if self.debug>0:
                        do_plot = True
                        print(" vectors differ")
                        

                if do_plot:
                    import matplotlib.pyplot as plt 

                    fig1, ax1 = plt.subplots(2, 1, figsize=(6,9), dpi=100)
                    fig1.axes[0].set_title("Comparing waveforms ({:s},{:d})-({:s},{:d})".format(fn1, n1, fn2, n2))
                    if s1 is None:
                        # Default integer scale
                        s1 = np.arange(v1.shape[0])
                        s2i = np.arange(v2i.shape[0])
                    
                    if v1.dtype.kind == 'c' or v2i.dtype.kind == 'c':
                        # Complex vectors, assume real scale, plot absolute
                        fig1.axes[0].plot(np.real(s), np.abs(v1i), label=vn1+" "+fn1)
                        fig1.axes[0].plot(np.real(s), np.abs(v2i), label=vn2+" "+fn2)
                    else:
                        # Real vectors
                        fig1.axes[0].plot(np.real(s), v1i, marker='.', label=vn1+" "+fn1)
                        fig1.axes[0].plot(np.real(s), v2i, marker='.', label=vn2+" "+fn2)
                    fig1.axes[0].legend(loc="upper right")
                    
                    fig1.axes[1].set_title("Difference vs tolerance")
                    fig1.axes[1].semilogy(np.real(s[i1]), abs_delta, marker='.', label="abs("+vn1+" - "+vn2+")")
                    fig1.axes[1].semilogy(np.real(s[i1]), tol, marker='.', label="tolerance", color="red")
                    fig1.axes[1].legend(loc="upper right")

                    plt.show()

                if not passed:
                    os.chdir(cwd)
                    return False
                
        os.chdir(cwd)
        return True

    def __call__(self):
        if not self._prepare():
            return False
        
        if self.dstlcfg.get("stop_after_preprocessing", "")=="valprep":
            print("Stopping")
            sys.exit(0)

        if not self._clean_files():
            return False

        if not self._simulate():
            return False

        if not self._collect():
            return False

        if not self._compare():
            return False

        # Cleanup after validation
        if self.cfg["cleanup"]:
            shutil.rmtree(self.wd, ignore_errors=True)
        
        return True


