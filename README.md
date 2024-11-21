![distiller](./distiller.svg) 

# VADistiller

Verilog-A Distiller converts SPICE3 device models from C to Verilog-A. It has been tested on Ngspice pre-master-44 models. The pycparser library is used for parsing the C code and producing the AST. A toobox for manipulating C ASTs is included with VA Distiller. 


# Obtaining Ngspice sources

Verilog-A Distiller works best on the device models in the Ngspice pre-master-44 branch. To obtain it, type
```
git clone -b pre-master-44 git://git.code.sf.net/p/ngspice/ngspice ngspice-pre-44
```

This creates directory ngspice-pre-44 and downloads the sources of the pre-master-44 branch. Next, you need to configure the sources. Create a build directory and enter it. We assume the build directory will be named `build` and will reside in the sources directory. Enter the sources directory and type 
```
./autogen.sh
mkdir build
cd build
../configure --with-x --with-readline=yes --enable-osdi --disable-debug
```


# Running the conversion

A large part of the conversion tools is already in place. At this point Verilog-A Distiller only partially converts the resistor model. To try it out edit configuration in nconfig.py. Set 
* `sources` to the path where the Ngspice sources are located
* `fake_libc` to the path where the pycparser's fake libc is located. 

Then run
```
python3 nconfig.py
```

VADistiller will read the resistor model, parse it, process it, and then dump the Verilog-A code. For now the Verilog-A code only contains the initial part of the model and its parameters. The actual equations are not converted yet. 

The converter has been tested under Debian 12. Your mileage may vary on other systems. Usually problems arise due to GCC extensions and system include files that can differ between operating systems. To fix these problems define dummy macros in nconfig.py under the `defines` section. 

Stay tuned for more. 


# Acknowledgement

Verilog-A Distiller is partially funded by NLNET as [NLNET project 2024-04-081](https://nlnet.nl/project/Verilog-A-distiller/). 
