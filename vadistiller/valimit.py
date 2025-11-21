# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

# Helper Verilog-A functions for implementing SPICE3-style limiting
# List the ones you use in config["verbatim_va_functions"]. 

# Verilog-A assumes limit functions always operate on a value returned by
# an access function (i.e. V(), I()). Unfortunately, in SPICE3 limit functions 
# almost always operate on quantities that are derived from those returned by 
# access functions, i.e. for a MOSFET the limiting function DEVfetlim operates 
# on a derived quantity vgs, which may be V(G,S) or V(G,D), depending on the 
# polarity of the voltages. The internal state variable used by the limit 
# function is therefore associated with vgs, not V(G,S) or V(G,D). 

# $limit(access_function, lim_function, ...) retrieves the corresponding old value 
# of the state variable and limits the value returned by the access function 
# (new value) by calling
#   limit_function(new value, old value, extra arguments ...)
# The value returned by limit_function is then used as the limited value and stored 
# in the state variable. 

# Furthermore, OpenVAF does not allow $limit calls in conditional statements. 
# This means thar conditional limiting must be performed outside $limit calls. 

# In Verilog-A we are limited to using only V() and I() values as $limit state. 
# Therefore we use the following workflow for limiting
# 1) Retrieve the old values of V() and I() and compute the old values 
#    of derived quantities. Retrieval of old values of V() and I() is 
#    done in the following way:
#      old access function value = $limit(access function, DEVlimitOldGet, extra arguments)
#    This will write the retrieved old value into the state variable as its new value 
#    but this is not a problem because in the end we will overwrite it with the 
#    correct new limited value. 
#    This step has to be coded manually. It replaces PLACEHOLDER_INPUT_BEFORE. 
# 2) Compute the new value of derived quantities from V() and I(). 
#    This step is translated automatically from SPICE3 code. 
# 3) Perform limiting, compute new values of derived quantities. 
#    This step is converted automatically from SPICE3 code. 
#    SPICE3 DEVlim* calls are replaced with calls to Verilog-A functions defined below 
#    (DEVpnjlim & co.). The last argument is an inout integer argument that is set to 1 
#    if limiting was applied, otherwise it is left unchanged. 
# 4) Check if the state variables need initialization. The exact procedure is listed below. 
#      If yes, initialize the new values of derived quantities to the respective initial values. 
#    Compute quantities that were retrieved in step 1) (i.e. V() and I()) 
#    from the limited derived quantities and write them as new values of 
#    the state variables by calling
#      new access function value = $limit(access function, DEVlimitNewSet, limited access function value, limiting applied flag)
#    If limiting applied flag is true, a discontinuity(-1) is raised to signal that limiting 
#    has taken place. 
#    The returned new access function values must be used for computing the limited 
#    derived quantities. 
#    This has to be coded manually. The this step replaces PLACEHOLDER_INPUT_AFTER. 
#
# Detection, whether the state variables needs initialization is done by calling 
#   initialize_limiting()
# The return value is True if limiting is being initialized (INIT_LIM OSDI flag is set). 
# For this to work the simulator must expose $simparam("iniLim") that reflects the 
# the presence of INIT_LIM OSDI flag with 1 and its absence with 0.  
# If this simulator parameter is not available, the following heuristic is used
#   If iteration==1 and
#      (analysis("dc") or analysis("statis") is true) and
#      analysis("nodeset") is true
#   This forces initialization in the first iteration of OP analysis, 
#   if it is not performed in the second or later step of a DC sweep. 
#
# If ENABLE_LIM OSDI flag is not set all $limit calls return the new 
# access function value and do not store anything the in corresponding state variable. 
# We assume in this case the INIT_LIM OSDI flag is never set. 
# If the Verilog-A limiting functions (DEVpnjlim & co.) return the new value 
# when new value equals old value, there is nothing further to do because no limiting 
# will be performed and nothing will be stored. So apart from a few lost CPU cycles
# everything is OK. 
#
# All this is not completely in spirit with the $limit functionality in Verilog-A
# as discussed with Geoffrey Coram. Supposedly the initialization of the state variable 
# should be specified by an attribute of the limit function and the simulator should 
# decode when to initialize the state variable based on the hint given by the attribute. 
# Unfortunately OpenVAF has o support for attributes so this is out of question. 
# Such initialization would go well hand in hand with nodesets. 
# 
# In SPICE the state initialization is performed by the models themselves 
# so the proposed approach is not that far from the original SPICE3 approach. 
# To make it work optimally the simulator must expose the iniLim
# parameter. Without it the state variable is always initialized, even when 
# the NR solver is run in continuation mode and we want to keep the old state 
# variable value from the previous run. This can break nodesets in some 
# simulators and cause unnecessary NR iterations that slow down the simulation. 

# This one is used for finding out if limiting needs initialization
# TODO: check if first iteration is 1 or 0 (in some other simulator)
DEVlimitInit = """
analog function integer initialize_limiting;
  integer il;
  begin
    il = $simparam("iniLim", -1);
    if (il<0) begin
      // iniLim not available, use heuristics
      initialize_limiting = 
        $simparam("iteration", 10)==1 && 
        (analysis("dc") || analysis("static")) && 
        analysis("nodeset");
    end else begin
      initialize_limiting = il;
    end
  end
endfunction
"""

# This one retrieves the old value of the state variable associated with 
# the access function used by the $limit call. 
DEVlimitOldGet = """
analog function real DEVlimitOldGet;
  input vnew, vold;
  real vnew, vold, result;
  begin
    DEVlimitOldGet = vold;
  end
endfunction
"""

# This one set the new value of the state variable associated with 
# the access function used by the $limit call. 
DEVlimitNewSet = """
analog function real DEVlimitNewSet;
  input vnew, vold, new_value, limited;
  real vnew, vold, new_value;
  integer limited;
  begin
    DEVlimitNewSet = new_value;
    if (limited) begin
      $discontinuity(-1);
    end
  end
endfunction
"""

# These functions actually perform limiting. 
# VADIstiller translates SPICE3 limit function calls to these 
# functions. 
# The following arguments are passed:
# - vnew, vold .. the new and the old value (input)
# - all extra arguments passed to $limit (input)
# - limiting_applied .. integer inout argument
#   Set to 1 if limiting is applied.
#   Left unchanged if no limiting is applied. 
DEVpnjlim = """
analog function real DEVpnjlim;
  input vnew, vold, vt, vcrit;
  inout limiting_applied;
  real vnew, vold, vt, vcrit, limited, arg;
  integer limiting_applied;
  
  begin
    limited = vnew;
    if ((vnew > vcrit) && (abs(vnew - vold) > (vt + vt))) begin
      // Positive vnew above vcrit, change greater than 2*vt
      if(vold > 0) begin
        arg = (vnew - vold) / vt;
        if(arg > 0) begin
          limited = vold + vt * ln(1+arg);
          limiting_applied = 1;
        end else begin
          limited = vold - vt * ln(1-arg);
          limiting_applied = 1;
        end
      end else begin
        limited = vt *ln(vnew/vt);
        limiting_applied = 1;
      end
    end else if (vnew<0) begin
      // Negative vnew, use ngspice limiting
      if (vold > 0) begin
        arg = -1*vold-1; 
      end else begin
        arg = 2*vold-1;
      end
      if (vnew<arg) begin
        limited = arg;
        limiting_applied = 1;
      end
    end 
    DEVpnjlim = limited;
  end
endfunction
"""

# Ngspice version of DEVpnjlim
DEVpnjlimNgspice = """
analog function real DEVpnjlim;
  input vnew, vold, vt, vcrit;
  inout limiting_applied;
  real vnew, vold, vt, vcrit, limited, arg;
  integer limiting_applied;
  
  begin
    limited = vnew;
    if ((vnew > vcrit) && (abs(vnew - vold) > (vt + vt))) begin
      // Positive vnew above vcrit, change greater than 2*vt
      if(vold > 0) begin
        arg = (vnew - vold) / vt;
        if(arg > 0) begin
          limited = vold + vt * (2+ln(arg-2));
          limiting_applied = 1;
        end else begin
          limited = vold - vt * (2+ln(2-arg));
          limiting_applied = 1;
        end
      end else begin
        limited = vt *ln(vnew/vt);
        limiting_applied = 1;
      end
    end else if (vnew<0) begin
      // Negative vnew, use ngspice limiting
      if (vold > 0) begin
        arg = -1*vold-1; 
      end else begin
        arg = 2*vold-1;
      end
      if (vnew<arg) begin
        limited = arg;
        limiting_applied = 1;
      end
    end 
    DEVpnjlim = limited;
  end
endfunction
"""

DEVfetlim = """
analog function real DEVfetlim;
  input vnew, vold, vto;
  inout limiting_applied;
  real vnew, vold, vto, vlimited;
  real vtsthi, vtstlo, vtox, delv, vtemp;
  integer limiting_applied;  
  begin
    vlimited = vnew;
    vtsthi = abs(2*(vold-vto))+2;
    // vtstlo = vtsthi/2 +2;
    vtstlo = abs(vold-vto)+1;
    vtox = vto + 3.5;
    delv = vnew-vold;
    
    if (vold >= vto) begin
      if(vold >= vtox) begin
        if(delv <= 0) begin
          /* going off */
          if(vlimited >= vtox) begin
              if(-delv > vtstlo) begin
              vlimited =  vold - vtstlo;
              end
          end else begin
            vlimited = max(vnew,vto+2);
          end
        end else begin
          /* staying on */
          if(delv >= vtsthi) begin
            vlimited = vold + vtsthi;
          end
        end
      end else begin
        /* middle region */
        if(delv <= 0) begin
          /* decreasing */
          vlimited = max(vnew,vto-0.5);
        end else begin
          /* increasing */
          vlimited = min(vnew,vto+4);
        end
      end
    end else begin
      /* off */
      if(delv <= 0) begin
        if(-delv >vtsthi) begin
          vlimited = vold - vtsthi;
        end
      end else begin
        vtemp = vto + 0.5;
        if(vnew <= vtemp) begin
          if(delv > vtstlo) begin
            vlimited = vold + vtstlo;
          end
        end else begin
          vlimited = vtemp;
        end
      end
    end
    if (vlimited!=vnew) begin
      limiting_applied = 1;
    end
    DEVfetlim = vlimited;
  end
endfunction
"""

DEVlimvds = """
analog function real DEVlimvds;
  input vnew, vold;
  inout limiting_applied;
  real vnew, vold, vlimited;
  integer limiting_applied;
  begin
    if (vold >= 3.5) begin
      if(vnew > vold) begin
        vlimited = min(vnew, (3 * vold) + 2);
      end else begin
        if (vnew < 3.5) begin
          vlimited = max(vnew, 2);
        end else begin
          vlimited = vnew;
        end
      end
    end else begin
      if(vnew > vold) begin
        vlimited = min(vnew, 4);
      end else begin
        vlimited = max(vnew, -0.5);
      end
    end
    DEVlimvds = vlimited;
    if (vlimited!=vnew) begin
      limiting_applied = 1;
    end
  end
endfunction
"""

DEVlimitlog = """
analog function real DEVlimitlog;
  input deltemp, deltemp_old, LIM_TOL;
  inout limiting_applied;
  real deltemp, deltemp_old, LIM_TOL, vlimited;
  integer limiting_applied;
  begin
    /* In Verilog-A one cannot cehck for nan values. 
      The first part of this function was removed. */

    /* Logarithmic damping of deltemp beyond LIM_TOL */
    if (deltemp > deltemp_old + LIM_TOL) begin
      vlimited = deltemp_old + LIM_TOL + log((deltemp-deltemp_old)/LIM_TOL)/log(10);
      limiting_applied = 1;
    end else if (deltemp < deltemp_old - LIM_TOL) begin
      vlimited = deltemp_old - LIM_TOL - log((deltemp_old-deltemp)/LIM_TOL)/log(10);
      limiting_applied = 1;
    end else begin
      vlimited = deltemp;
    end
    DEVlimitlog = vlimited;
  end
endfunction
"""
