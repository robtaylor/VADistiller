# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import os, shutil, subprocess, textwrap
import numpy as np

from .rawfile import rawread


class Validator:
    """
    Model validator. 

    Constructor arguments:
    * *config* .. validation config 
    * *dstlcfg* .. distiller config
    * *debug* .. if >0 prints debug messages

    Validation config is a dictionary with the following entries:
    * compiler .. path to the OpenVAF compiler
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
        * optional relative tolerance reference (string)
          * point .. uses value at individual components as reference 
          * global .. uses absolute maximum across whole vector as reference
    """
    def __init__(self, config, dstlcfg, debug=0):
        self.cfg = config
        self.dstlcfg = dstlcfg
        self.debug = debug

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
        cmdline = [ self.cfg["compiler"], "--allow", "variant_const_simparam", self.dstlcfg["va_file"] ]
        try:
            subprocess.run(cmdline, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        except subprocess.CalledProcessError as e:
            print("Verilog-A compiler error:")
            print(textwrap.indent(e.stderr.decode("utf-8"), " "*2))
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
            ret = subprocess.run(cmdline, capture_output=False, check=True)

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
                ret = subprocess.run(cmdline, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                if self.debug>1:
                    print(textwrap.indent(ret.stdout.decode("utf-8"), " "*5))
                pass
            except subprocess.CalledProcessError as e:
                print("     Simulation failed, error output:")
                print(textwrap.indent(e.stderr.decode("utf-8"), " "*7))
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

            # Initial skip, apply to both scales
            skip1 = pair.get("skip", 0)
            skip2 = pair.get("skip", 0)
            
            # Get scales, if available
            have_scale = False
            if len(pair["file1"])>2 and len(pair["file2"])>2:
                have_scale = True
                sn1 = pair["file1"][2]
                sn2 = pair["file2"][2]
                
                if sn1 not in f1.names:
                    if self.debug>0:
                        print("  scale", sn1, "not found in", fn1)
                    os.chdir(cwd)
                    return False
                
                s1 = f1[sn1]

                if sn2 not in f2.names:
                    if self.debug>0:
                        print("  scale", sn2, "not found in", fn2)
                    os.chdir(cwd)
                    return False
                
                s2 = f2[sn2]

                # We are interpolating onto the scale of the first file. 
                # Scale of the second file must be monotonically increasing. 
                if not np.all(np.diff(s2)>0):
                    if self.debug>0:
                        print("  scale of second file not monotonically increasing")
                    os.chdir(cwd)
                    return False

                # Check if first file's scale start lies outside second file's scale, adjust skip
                if s1[skip1]<s2[skip2]:
                    # Adjust skip1
                    ndxs = np.where(s1>=s2[skip2])[0]
                    if ndxs.shape[0]<1:
                        if self.debug>0:
                            print("  cannot adjust skip for first scale")
                        os.chdir(cwd)
                        return False
                    skip1 = ndxs[0]
                    
                # Check if the first file's scale lies outside the second file's scale. 
                # If yes, interpolation is not possible. 
                if s1.max()>s2.max():
                    if self.debug>0:
                        print("  second file scale end lies outside of the first file scale end")
                    os.chdir(cwd)
                    return False

                s1 = s1[skip1:]
                s2 = s2[skip2:]
            else:
                s1, s2 = None, None
            
            # Go through all vectors
            for vspec in vecs:
                if len(vspec)==3:
                    vn1, vn2, abstol = vspec 
                    refcomp = "point"
                else:
                    vn1, vn2, abstol, refcomp = vspec 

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

                v1 = v1[skip1:]
                v2 = v2[skip2:]

                if have_scale and pair.get("interpolate", False):
                    # We have defined scales, interpolate from f2 to scale of f1
                    v2i = np.interp(s1, s2, v2)
                    s2i = s1
                else:
                    # No interpolation, compare lengths
                    v2i = v2
                    s2i = s2
                    if not (v1.shape == v2.shape):
                        if self.debug>0:
                            print("vector sizes do not match.")
                        os.chdir(cwd)
                        return False

                if pair.get("trivial_allowed", False)==False:
                    # Trivial vectors are an error
                    if (v1==0).all():
                        if self.debug>0:
                            print("first vector", vn1, "is trivial")
                        os.chdir(cwd)
                        return False
                    if (v2i==0).all():
                        if self.debug>0:
                            print("second vector", vn2, "is trivial")
                        os.chdir(cwd)
                        return False

                # Compare components
                a1 = np.abs(v1)
                a2 = np.abs(v2i)
                if refcomp=="point":
                    a = np.where(a1>a2, a1, a2)
                else:
                    a = max(a1.max(), a2.max())*np.ones(a1.shape[0])
                a = a * reltol
                tol = np.where(a>abstol, a, abstol)
                
                delta = v1-v2i
                abs_delta = np.abs(delta)
                abs_delta_tol = np.abs(delta/tol)
                max_delta_tol = abs_delta_tol.max()
                
                # Indices where abs(delta/tol) is maximal
                ndxs = np.where(abs_delta_tol==max_delta_tol)[0] 
                
                # If abs(delta)>abstol at any of these indices, report details
                if (abs_delta[ndxs]>=abstol).any():
                    pos = ndxs[0]
                    print(" max delta/tol= {:.2e}".format(max_delta_tol), "ndx=", pos, end="")
                    if have_scale:
                        print(" scl1=", s1[pos], end="")
                        # Print scl2 only if no interpolation is used
                        if not pair.get("interpolate", False):
                            print(" scl2=", s2[pos], end="")
                        
                if (abs_delta<=tol).all():
                    if self.debug>0:
                        print(" OK")
                else:
                    if self.debug>0:
                        print(" vectors differ")
                        
                        import matplotlib.pyplot as plt 

                        fig1, ax1 = plt.subplots(2, 1, figsize=(6,9), dpi=100)
                        fig1.axes[0].set_title("Differing waveforms (%s,%d)-(%s,%d)" % (fn1, n1, fn2, n2))
                        if s1 is None:
                            # Default integer scale
                            s1 = np.arange(v1.shape[0])
                            s2i = np.arange(v2i.shape[0])
                        
                        if v1.dtype.kind == 'c' or v2i.dtype.kind == 'c':
                            fig1.axes[0].plot(np.real(s1), np.abs(v1), label=vn1+" "+fn1)
                            fig1.axes[0].plot(np.real(s2i), np.abs(v2i), label=vn2+" "+fn2)
                        else:
                            fig1.axes[0].plot(np.real(s1), v1, label=vn1+" "+fn1)
                            fig1.axes[0].plot(np.real(s2i), v2i, label=vn2+" "+fn2)
                        fig1.axes[0].legend(loc="upper right")
                        
                        fig1.axes[1].set_title("Difference vs tolerance")
                        fig1.axes[1].semilogy(np.real(s1), abs_delta, label="abs("+vn1+" - "+vn2+")")
                        fig1.axes[1].semilogy(np.real(s1), tol, label="tolerance", color="red")
                        fig1.axes[1].legend(loc="upper right")

                        plt.show()

                    os.chdir(cwd)
                    return False
                
        os.chdir(cwd)
        return True

    def __call__(self):
        if not self._prepare():
            return False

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


