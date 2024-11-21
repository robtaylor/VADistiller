![distiller](./distiller.svg) 

# Verilog-A Distiller

Verilog-A Distiller converts SPICE3 device models from C to Verilog-A. It is intended primarily for converting [Ngspice](https://ngspice.sourceforge.io/) device models. The generated models can be used in Ngspice itself or in [VACASK](https://codeberg.org/arpadbuermen/VACASK). Since the generated models are implemented in Verilog-A they should also work in other simulators. Due to varying support for Verilog-A $limit your mileage may vary, mostly in terms of convergence. 

VADistiller uses the [pycparser library](https://pypi.org/project/pycparser/) for parsing the C code and producing the abstract syntax tree (AST). A toolbox for manipulating C ASTs is included with VADistiller. You will also have to install gcc because VADistiller uses its preprocessor (cpp). The preprocessor must be in the system PATH. 


# Obtaining Ngspice sources

VADistiller works best on the device models in the Ngspice pre-master-44 branch. To obtain it, type
```
git clone -b pre-master-44 git://git.code.sf.net/p/ngspice/ngspice ngspice-pre-44
```

This creates directory ngspice-pre-44 and downloads the sources of the pre-master-44 branch. Next, you need to configure the sources. We assume the build directory will be named `build` and will reside in the sources directory. Enter the sources directory and type 
```
./autogen.sh
mkdir build
cd build
../configure --with-x --with-readline=yes --enable-osdi --disable-debug
```


# Running the conversion

A large part of the conversion tools is already in place. At this point VADistiller only partially converts the resistor model. To try it out edit configuration in nconfig.py. The following settings should be verified and possibly altered:  
* `sources` .. the path where the Ngspice sources are located, 
* `fake_libc` .. the path where the pycparser's fake libc is located. 

Then run
```
python3 nconfig.py
```

VADistiller will read the resistor model, parse it, process it, and then dump the Verilog-A code. For now the Verilog-A code only contains the initial part of the model and its parameters. The actual equations are not converted yet. 

The converter has been tested under Debian 12. Your mileage may vary on other systems. Usually problems arise due to GCC extensions and system include files that can differ between operating systems. To fix these problems define dummy macros in nconfig.py under the `defines` section. 

Stay tuned for more. 


# Acknowledgement

Verilog-A Distiller is partially funded by NLNET as [NLNET project 2024-04-081](https://nlnet.nl/project/Verilog-A-distiller/). 
