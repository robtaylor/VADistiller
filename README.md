<!--
SPDX-FileCopyrightText: 2025 Arpad Buermen

SPDX-License-Identifier: AGPL-3.0-or-later
-->

![distiller](./distiller.svg) 

# Verilog-A Distiller

Verilog-A Distiller converts SPICE3 device models from C to Verilog-A. It is intended primarily for converting [Ngspice](https://ngspice.sourceforge.io/) device models. The generated device models can be used in Ngspice itself or in [VACASK](https://codeberg.org/arpadbuermen/VACASK). Since the generated device models are implemented in Verilog-A they should also work in other simulators. Due to varying support for Verilog-A $limit your mileage may vary, mostly in terms of convergence. 

VADistiller uses the [pycparser library](https://pypi.org/project/pycparser/) for parsing the C code and producing the abstract syntax tree (AST). A toolbox for manipulating C ASTs is included with VADistiller. You will also have to install gcc because VADistiller uses its preprocessor (cpp). The preprocessor must be in the system PATH. 

# Which models does it convert and validate? 

See the [models](models) directory for the converted device models. Older device models may change/improve with newer versions of the converter. 

|Verilog-A device (SPICE)  |File        |Module       |
|--------------------------|------------|-------------|
|Linear resistor           |resistor.va |sp_resistor  |
|Linear capacitor          |capacitor.va|sp_capacitor |
|Linear inductor           |inductor.va |sp_inductor  |
|Diode (levels 1 and 3)    |diode.va    |sp_diode     |
|Gummel-Poon BJT                   |bjt.va      |sp_bjt       |
|JFET level 1 (Schichman-Hodges)   |jfet1.va    |sp_jfet1     |
|JFET level 2 (Parker-Skellern)    |jfet2.va    |sp_jfet2     |
|MESFET level 1 (Statz et. al.)    |mes1.va     |sp_mes1      |
|MOSFET level 1 (Schichman-Hodges) |mos1.va     |sp_mos1      |
|MOSFET level 2 (Grove-Frohman)    |mos2.va     |sp_mos2      |
|MOSFET level 3 (empirical)        |mos3.va     |sp_mos3      |
|MOSFET level 6 (Sakurai-Newton)   |mos6.va     |sp_mos6      |
|MOSFET level 9 (modified level 3) |mos9.va     |sp_mos9      |

# Obtaining Ngspice sources

VADistiller works best on the device models in the Ngspice pre-master-45 branch. Because pre-master-45 is a fast moving target it is recommended to use a particular commit. For convenience there is a fork available at Sourceforge. The vadng-pre-45 branch is the one to use. This branch also contains some changes needed by VADistiller-generated device models. Until these changes are accepted in mainline Ngspice use the forked repository. Type 
```
git clone -b vadng-pre-45 https://git.code.sf.net/u/arpadbuermen/ngspice ngspice-pre-45
```

This creates directory ngspice-pre-45 and downloads the sources of the vadng-pre-45 branch which is based on the pre-master-45 branch. Next, you need to configure the sources. We assume the build directory will be named `build` and will reside in the sources directory. Enter the sources directory and type 
```
./autogen.sh
mkdir build
cd build
../configure --with-x --with-readline=yes --enable-osdi --disable-debug --enable-nobypass --disable-openmp
```

`--enable-nobypass` disables element bypassing so that comparison of built-in and converted device models in various Ngspice benchmarks will be fair. OpenMP needs to be disabled (`--disable-openmp`) because it is applied to all OSDI devices. For small devices that evaluate quickly this actually slows down the simulation significantly due to OpenMP's overhead. 

If you want to validate the converted device models you will need Ngspice pre-45 or newer. Therefore build it
```
make
```

and install it to /usr/local
```
sudo make install
```

Make sure /usr/local/bin is in the PATH. 


# Running the conversion

For now none of the processed device models use dynamic time warping (DTW) during validation. If DTW will be used someday you will have to create a Python virtual environment first
```
python3 -m venv --system-site-packages <path to virtual environment>
```

and then install the dtw-python package into the virtual environment by typing
```
<path to virtual environment>/bin/pip3 install dtw-python
```

Before running the conversion, activate the environment by typing
```
source <path to virtual environment>/bin/activate
```

A large part of the conversion tools is already in place. Before running the conversion edit the configuration in xlat_cfg.py. The following settings in the `config` variable should be verified and possibly altered:  
* `sources` .. the path where the Ngspice sources are located, 
* `fake_libc` .. the path where the pycparser's fake libc is located. 

Also check the `validation` variable and edit the following settings:
* `compiler` .. path to the OpenVAF-reloaded compiler, 
* `vacask`.. path to the VACASK simulator, will replace $(VACASK) in command lines run by the validator. 
* `ngspice` .. path to the Ngspice simulator, will replace $(NGSPICE) in command lines run by the validator. 

You will need OpenVAF-reloaded for compiling the device models before they get validated. You can get the binaries [here](https://fides.fe.uni-lj.si/openvaf/download/). Get the latest osdi_0.4 version because VACASK does not support older versions of the OSDI API. The osdi_0.4 version of the OpenVAF-reloaded binary is named `openvaf-r`. 

If you install VACASK a nice summary of the compiled device model will be printed after the conversion. If you don't have VACASK conversion will still be performed but the device model summary won't be printed. You can get the latest nightly build [binary packages](https://fides.fe.uni-lj.si/vacask/download/) or you can compile it from [source code](https://codeberg.org/arpadbuermen/VACASK). 

To start the conversion run 
```
python3 xlat.py
```

VADistiller will read the SPICE3 device models, parse them, process them, and then dump the Verilog-A code in the `models` directory. After conversion each device model will be validated. For validation you need OpenVAF-reloaded (the osdi_0.4 version) and Ngspice (pre-45 or newer). 

Loading the SPICE3 device model source code is slow. To speed up development of VADistiller the loaded device models and converter configuration are dumped to a .pck file. The next time you run the conversion the converter object with the SPICE3 sources is loaded from the corresponding .pck file which is much faster. Each SPICE3 device model has its own configuration file. The names of the configuration files are `xlat_<model_name>.py`. All configured device models are listed in the `xlat_cfg.py` in the `what` list. The `xlat.py` script has the following command line syntax:
```
python3 xlat.py [options] [model1 model2 ...]
``` 

If no device model is specified all configured device models are converted. If you change the configuration of a device the SPICE3 source files must be reloaded. Option `-f` forces loading of the device model sources even if a .pck file is available. To force source file loading you can also delete the .pck file before running the conversion. By specifying the `-c` option the device model validation step is skipped. Similarly, specifying the `-v` option skips the conversion step and performs only device model validation. A short help is printed if you specify the `-h` option. 

Some device models create internal nodes that correspond to quantities like device currents so that they can later be accessed as opvars. To disable adding opvars that cause extra internal nodes to be created set `opvars_intnodes` variable in xlat_cfg.py to False. 

Shot and flicker noise in SPICE3 device models are computed from device current which is the sum of the resistive and the reactive current. To be able to include the reactive current in computations internal nodes are created by OpenVAF that correspond to those currents. In classical SPICE3 noise analysis only the resistive current is used so there is no need to create internal nodes for reactive currents. If you do not intend to use the device model in advanced noise analyses you can disable the creation of these internal nodes by setting the `simplified_noise` variable in xlat_cfg.py to True. If you do that only the resistive current will be used for computing the shot and the flicker noise. 

A call to $simparam in OpenVAF-generated device models is expensive (this is a weakness of OpenVAF) so it should be used sparingly. Some $simparam values are accessed as part of device model initialization code (in devsetup.c and devtemp.c). To reduce the number of $simparam calls they should be moved to compiled device model initialization code. To allow OpenVAF to do that $siparam calls must be assigned to constants in the device models generated by VADistiller. When compiling these device models OpenVAF issues warnings that a $simparam is accessed at constant initialization (which by the way is what we want). To disable this warning `--allow variant_const_simparam` is added to the OpenVAF command line. 

The converter has been tested under Debian 13. Your mileage may vary on other systems. Usually problems arise due to GCC extensions and system include files that can differ between operating systems. To fix these problems define dummy macros in xlat_cfg.py under the `defines` section of the `config` variable. 

Stay tuned for more. 


# Acknowledgement

[This project](https://nlnet.nl/project/Verilog-A-distiller/) is partially funded through [NGI0 Commons Fund](https://nlnet.nl/commonsfund), a fund established by [NLnet](https://nlnet.nl) with financial support from the European Commission's [Next Generation Internet](https://ngi.eu) program. Learn more at the [NLnet project page](https://nlnet.nl/project/Verilog-A-distiller).

[<img src="https://nlnet.nl/logo/banner.png" alt="NLnet foundation logo" width="20%" />](https://nlnet.nl)
[<img src="https://nlnet.nl/image/logos/NGI0_tag.svg" alt="NGI Zero Logo" width="20%" />](https://nlnet.nl/commonsfund)