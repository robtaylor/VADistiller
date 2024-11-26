import os, shutil, subprocess, textwrap
import numpy as np

from .rawfile import rawread


class Validator:
    """
    Model validator. 

    Constructor arguments:
    * *config* .. validation config 
    * *dstl* .. distiller object
    * *debug* .. if >0 prints debug messages

    Validation config is a dictionary with the following entries:
    * compiler .. path to the OpenVAF compiler
    * workdir .. path to the directory where validation will be 
      performed. If no such directory exists it is created. 
    * vacask .. path to VACASK for dumping compiled model information
      If VACASK is not found, this step is skipped. 
    * cleanup .. if True the directory contents will be erased
      before validation
    * ngspice .. path to Ngspice simulator, vresion pre-44 or newer 
      (will replace $(NGSPICE) in validation command lines)
    * files .. a dictionary with file name as key and file content for value
    * run .. a list of lists, each list specifying the command line of one 
      simulator invocation
    * reltol .. relative comparison tolerance
    * check .. a list of dictionaries with the following entries:
      * file1 .. (first raw file name, plot index)
      * file2 .. (second raw file name, plot index)
      * scale .. optional, tuple of scale vector names corresponding to 
        each file. If given, linear interpolation of vectors from the first
        file to the scale of the second file is performed before 
        comparison. The scale of the first file must be monotonically 
        increasing. 
      * vectors .. a list of tuples with the following entries: 
        * vector name (first file)
        * vector name (second file)
        * absolute tolerance used in comparison
    """
    def __init__(self, config, dstl, debug=0):
        self.cfg = config
        self.dstl = dstl
        self.dstlcfg = dstl.cfg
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

        self.wd = self.cfg["workdir"]

        # Remove before creating
        if self.cfg["cleanup"]:
            shutil.rmtree(self.wd, ignore_errors=True)

        # Create directory
        if os.path.exists(self.wd):
            if not os.path.isdir(self.wd):
                # Exists and is not a directory
                if self.debug>0:
                    print("  Validation directory exists and is a file.")
                return False
        else:
            # Does not exists
            os.makedirs(self.wd)

        # Copy file to workdir
        if self.debug>0:
            print("Copying model")
        if len(self.dstl.data["dumped_files"])<=0:
            raise Exception("No model dumped by distiller.")
        # Copy first dumped file
        vafile = self.dstl.data["dumped_files"][0]
        shutil.copy(vafile, self.wd)

        # Get current dir, enter workdir
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        # Build
        if self.debug>0:
            print("Building model")
        cmdline = [ self.cfg["compiler"], self.dstlcfg["va_file"] ]
        try:
            subprocess.run(cmdline, capture_output=False, check=True)
        except subprocess.CalledProcessError:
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

    def _cleanup(self):
        """
        Remove old output files. 
        Ignore files that do not exist. 
        """
        cwd = os.getcwd()
        os.chdir(self.wd)
        
        self.filenames = set()
        for pair in self.cfg["check"]:
            f1, _ = pair["file1"]
            f2, _ = pair["file2"]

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

            if self.debug>0:
                print("  ", " ".join(cmdline))
            try:
                ret = subprocess.run(cmdline, capture_output=True, check=True)
                if self.debug>1:
                    print(textwrap.indent(ret.stdout.decode("utf-8"), " "*5))
                pass
            except subprocess.CalledProcessError:
                print("     Simulation failed.")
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
            fn1, n1 = pair["file1"]
            fn2, n2 = pair["file2"]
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

            # Get scales, if available
            if "scale" in pair:
                sn1, sn2 = pair["scale"]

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

                if not np.all(np.diff(s1)>0):
                    if self.debug>0:
                        print("  scale of first file not monotonically increasing")
                    os.chdir(cwd)
                    return False

                if s2.min()<s1.min() or s2.max()>s1.max():
                    if self.debug>0:
                        print("  second file scale lies outside of the first file scale")
                    os.chdir(cwd)
                    return False

            else:
                s1, s2 = None, None
            
            # Go through all vectors
            for vn1, vn2, abstol in vecs:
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

                if s1 is not None:
                    # We have defined scales, interpolate from f1 to f2
                    v1 = np.interp(s2, s1, v1)
                    v1o = v1
                else:
                    # No scale, compare lengths
                    if not (v1.shape == v2.shape):
                        if self.debug>0:
                            print("vector sizes do not match.")
                        os.chdir(cwd)
                        return False

                # Compare components
                a1 = np.abs(v1)
                a2 = np.abs(v2)
                a = np.where(a1>a2, a1, a2)*reltol
                tol = np.where(a>abstol, a, abstol)

                delta = v1-v2
                if (np.abs(delta)<=tol).all():
                    if self.debug>0:
                        print("OK")
                else:
                    if self.debug>0:
                        print("vectors differ, max delta=", np.abs(delta).max())
                        
                        import matplotlib.pyplot as plt 

                        fig1, ax1 = plt.subplots(1, 1)
                        fig1.axes[0].set_title('Differing waveforms')
                        if s1 is not None:
                            fig1.axes[0].plot(s1, v1o, label=fn1+" "+str(n1))
                            fig1.axes[0].plot(s2, v2, label=fn2+" "+str(n2))
                        else:
                            fig1.axes[0].plot(arange(v1.shape[0]), v1, label=fn1+" "+str(n1))
                            fig1.axes[0].plot(arange(v2.shape[0]), v2, label=fn2+" "+str(n2))
                        plt.show()

                    os.chdir(cwd)
                    return False
                
        os.chdir(cwd)
        return True

    def __call__(self):
        if not self._prepare():
            return False

        if not self._cleanup():
            return False

        if not self._simulate():
            return False

        if not self._collect():
            return False

        if not self._compare():
            return False

        return True


