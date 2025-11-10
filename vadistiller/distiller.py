# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

from . import m_loading, m_basics, m_structs, m_params, m_vans
from . import m_setup, m_temp, m_load, m_noise, m_xlat, m_msgs
from . import m_opt_par, m_output, m_toplevel, m_goto

class VADistiller(
    # Derive class from mixins
    m_loading.LoadingMixin, 
    m_basics.BasicsMixin, 
    m_structs.StructsMixin, 
    m_params.ParametersMixin, 
    m_vans.VANamespaceMixin, 
    m_setup.SetupMixin, 
    m_temp.TempMixin, 
    m_load.LoadMixin, 
    m_noise.NoiseMixin, 
    m_xlat.TranslationMixin, 
    m_msgs.MessagesMixin, 
    m_opt_par.OptParMixin, 
    m_output.VAOutputMixin, 
    m_toplevel.ToplevelMixin, 
    m_goto.GotoMixin
):
    """
    Main Verilog-A Distiller class.  

    Config is a dictionary with following members:
    
    Generic config
    * model_variant .. model variant name
    * outvars_intnodes .. add a note that this model exposes output variables 
      that cause extra internal nodes to be added by OpenVAF. 
    * simplified_noise .. add a note that a simplified noise model is used
      (valid only for small-signal noise analysis because only the DC part of 
      the current is used for computing the shot and the flicker noise density). 
      If False a note is added stating that the full noise model is used and 
      that OpenVAF may add extra internal nodes to the model. 
    * irrelevant_variant_flags .. a set of flags (currently "outvars_intnodes", 
      "simplified_noise") that do not affect this model. Used in deciding 
      whether a model variant will be generated or not. Assumed empty if not 
      given. 
    * style .. 'ngspice' or 'spice3'
    * sources .. path to spice sources
    * devices_directory .. path relative to sources where SPICE3 device sources are located
    * output_directories .. list of paths where to store Verilog-A modules
      If some path does not exist it is not created. 
    * version .. version string of the device sources, if not given 
      'git describe --tags' is used on the sources directory
    * version_origin .. origin of the used SPICE3 model sources
    * fake_libc .. location of the pycparser fake libc file. Under Debian usually 
      '/usr/share/python3-pycparser/fake_libc_include'
    * header_path .. list of paths to extra include files. Relative to sources. 
    * defines .. dictionary of (macro: definition) pairs that are passed to 
      the C preprocessor (-D option). 
    * genmodel_struct .. name of the GENmodel SPICE3 struct
    * geninstance_struct .. name of the GENinstance SPICE3 struct 
    * initial_if_folding .. dictionary of values used for initial if folding
    * ckt_member_translate .. translation of ckt structure members 
      Values in the dictionary are tuples of the form
      * name of the constant where this ckt member will be stored.
        If None, the string holding Verilog-A expression will be inserted 
        in the code where a ckt member os referenced. 
      * string holding Verilog-A expression into which the ckt member is translated. 
        C AST IDs will be abused for storing these strings in the AST. 
      * an optional string specifying the forced C namespace for this ckt member. 
        This is for forcing load local $simparams to become constant $simparams. 
    * cp_var_translate .. translation of cp_getvar() calls. Same as ckt_member_translate. 
      If the string into which the cp_getvar() call is translated is None, default 
      translation is performed, i.e. constant name is equal to cp_getvar name, 
      and the translation is $simparam(cp_getvar_name, default). 
	  * off_parameter .. name of the off parameter. Used in DEVload() processing. 
    * multiplier_parameter .. multiplier instance parameter name
    * initialize_variables .. if True all integer and real variables 
      without initialization are initialized to 0
    * output_preprocessed_code .. if True prints preprocessed C code
    * stop_after_preprocessing .. stops after preprocessing of the given part 
      of the model is finished. Possible values: 
      * defs .. definitions
      * structs .. structures
      * params .. parameters
      * mapping .. name mapping
      * setup .. setup function
      * temp .. temp function
      * load .. load function
      * noise .. noise function
    
    Device-specific config
    * input_files .. a dictionary with AST tag for key and file name for value. 
      These files are loaded and used in conversion. Certain tags are reserved: 
      * defs .. structure definitions (header file)
      * dev .. parameter lists
      * param .. instance parameter setters
      * mparam .. model parameter setters
      * ask .. instance parameter getters
      * mask .. model parameter getters
      * setup .. device setup
      * temp .. device temperature dependence
      * load .. device load function (dc and transient)
      * noise .. device noise evaluation
    * tree_patches .. dictionary of tree patches. These patches are matches 
      based on te compiled AST. 
      AST tag is the key. Values are lists of tuples where the first member 
      is the old code and the second member is the new code. 
    * comments .. comments to add in the file header
    * va_file .. output Verilog-A file name
    * va_module .. Verilog-A module name
    * terminals .. list of Verilog-A terminal names in the same order as in SPICE
    * internals_xlat .. dictionary translating SPICE3 names of internal nodes 
      into Verilog-A names
    * flows_xlat .. dictionary translating SPICE3 internal flow node names
      into Verilog-A branch names
    * graft_internals .. internal nodes to graft, a set with tuples for entries. 
      Tuple members
      * Verilog-A node name 
      * (mock) node field name
    * graft_matrix_entries .. matrix entries to graft, a dictionary with 
      (mock) matrix entry field name and tuple for value. 
      Tuple members
      * node1 field name
      * node2 field name
    * ground_unconnected_terminals .. Verilog-A names of terminals that 
      should be grounded if they are unconnected, a list of strings. 
    * structures .. dictionary of structures to process. 
      C namespace name is the key. Values are lists with members:
      * descriptive name
      * disambiguation prefix for mapping into VA namespace
      * tag under which the AST holding the declaration is stored
      * declaration name
      C namespace names mod and inst are reserved for model and instance 
      data structure. 
    * graft_cname .. dictionary of grafted C namespace entries. 
      C namespace name is the key. Values are lists of tuples with members
      * C type
      * C name
      * optional array size (None means it is a scalar)
      * optional block index (for local variables, None means not given)
      * optional initializer (None means no initializer)
      * optional initial usage count (0 by default)
        For names that are used only in verbatim code parts to prevent 
        the converter from removing them as unused variables. 
    * model_params_table .. model parameter table name
    * instance_params_table .. instance parameter table name
    * ignore .. dictionary of C namespace entries to ignore.
      Each value is a list of compiled regular expressions. 
      The following keys are supported
      * state .. states to ignore
        This can be a compiled regexp or a tuple holding a regexp and an
        index. In the latter case both conditions must be matched 
        (name and index). All assignments to ignored states are removed. 
      * mpar, ipar .. model and instance parameters to ignore
        List entry can also be a tuple (compiled regexp, checker function). 
        The checker function has two arguments: parameter descriptor and 
        distiller object. On match it should return True. 
      * mod, inst .. model and instance structure fields to ignore
        All assignments to ignored fields are removed. 
      * setup, temp, load, noise .. local variables to ignore
        in respective C namespaces. Each pattern is either
        * a regexp matching local variables in all blocks
        * (regexp, index) matching a local variable in a particular block
        All assignments to ignored local variables are removed. 
    * instance_params_rename .. dictionary specifying new names for instance parameters
    * model_params_rename .. dictionary specifying new names for model parameters 
    * graft_model_params .. a dictionary of instance parameters to graft with 
      parameter name for key. Each entry is a dictionary with the following keys: 
      * descr .. parameter description
      * type .. parameter type (int, double)
      * outvar .. True for output variables (gettable parameters)
      * member_name .. name of the field where the parameter is stored in 
        the instance/model structure
      * isAlias .. is parameter an alias
      * given_flag_name .. given flag field name
      * value_var .. name of the value variable
      * object_var .. name of the instance/model object variable
      * ckt_var .. name of the circuit structure variable
      * script .. compiled C script for reading/writing the parameter
      * vascript .. Verilog-A script for reading/writing the parameter. 
        If given, value_var, object_var, ckt_var, and script are ignored. 
        If None no getter/setter is assumed. 
      If a parameter already exists its descriptor is updated. 
    * graft_instance_params .. same as previous, this time for instance parameters
    * instance_param_write_func .. name of instance parameter setter function
    * model_param_write_func .. name of model parameter setter function
    * instance_param_read_func .. name of instance parameter getter function
    * model_param_read_func .. name of model parameter getter function
    * setup_func .. name of device setup function
    * temp_func .. name of device temperature dependence function
    * load_func .. name of device load function
    * noise_func .. name of device noise evaluation function
    * verbatim_va_functions .. list of Verilog-A analog function definitions
      that are added to the module. 
    * output_va_fragments .. dictionary with identifier names and corresponding 
      Verilog-A fragments that will replace them
    * tag_react_model .. detect reactance model and tag it with placeholders
      PLACEHOLDER_REACT_BEFORE and PLACEHOLDER_REACT_AFTER. 
    * code_segments .. output code segments in the order of appearance. 
      A list of tuples holding
      * AST tag given at file load
      * function name
    * skip_residuals .. do not dump residuals. The user must specify residuals
      manually in the va_code section. 
    * va_code .. custom Verilog-A code dumped after sections of converted C code
      Keys are tuples of the form (AST tag, function name) matching those in 
      code_segments. 
    * va_uses_ckt_member .. list of ckt structure members used by this device that will
      be assumed to be encountered even if they do not appear in C code. (those used in 
      Verilog-A fragments via [##]) Each entry is a pair of the form
      * ckt member name
      * C namespace where to define it 
        (const for global constants or lconst for load function constants)
    * numint_cddt .. dictionary of NIintegrate() calls that should be handled 
      as c ddt(v) instead of default ddt(q). Capacitance variable name 
      is the key. Values are tuples holding 
        * voltage variable name given as a tuple of the form 
          * (namespace, name) for ordinary namespace members or 
          * (namespace, name, index) for local variables
        * scaling factor to multiply voltage with before ddt(). After ddt() 
          the result is divided by unscaling factor. Same syntax as for 
          voltage variable must be used. 
          If None scaling is not applied. 
        * unscaling_factor for dividing the ddt() result. Must not be 0. 
          Same syntax as for voltage variable must be used. 
          If None, unscaling is not applied. 
        * Flag that enables the removal of assignments to current variable 
          (3rd argument to NIintegrate()). Needs to be False for models 
          that share the same current variable across multiple NIintegrate() 
          calls. 
    * outvar_model_var .. model structure pointer variable for translating 
      instance parameter getters (output variable assignment). If None, no 
      translation of model structure fields is performed. 
    * exclude_jacobian_terms .. list of Jacobian terms that will be excluded from 
      processing when looking for linear and nonlinear terms (e.g. various 
      polarity and orientation terms). Each term is a tuple (cname, name) or 
      (cname, name, index) (for local variables). 
    * exclude_assignments .. list of variables for which assignments to them 
      are not subject to nonlinear term removal. See exclude_jacobian_terms for format. 
    * linear_jacobian_terms .. list of Jacobian terms that will be treated as 
      linear, no matter what. See exclude_jacobian_terms for format. 
      These terms multiplied by respective voltages are added to the residuals. 
      If not sure, make a term linear. It might increase numerical error, because 
      the same terms will be first subtracted and then added to the residuals. 
      The resulting residuals will be mathematically correct. 
    * nonlinear_jacobian_terms .. list of Jacobian terms that will be treated as 
      nonlinear, no matter what. See exclude_jacobian_terms for format. 
      These terms are removed from the residuals and from all their dependencies. 
      This results in smaller numerical error. But if incorrect terms are labelled 
      as nonlinear, the residuals are mathematically incorrect. 
    * forced_removal_nonlinear_terms .. these terms will be removed from equivalent 
      currents, i.e. treated as nonlinear conductances. They are removed despite 
      not being detected as nonlinear Jacobian terms. 
    * rename_noise .. dictionary specifying the noise sources that should be renamed
      Key is a tuple with the following members
      * reference function name (I or V)
      * node1/branch name
      * node2/None
      * old noise source name
      Value is a tuple holding 
      * the new name
      * macro name that enables renaming (unconditional if None)
      A renamed source (even if conditionally renamed) is not subject to noise 
      source merging. 
    * merge_noise .. dictionary with noise source name as key and noise source type
      for value. For each listed noise source name all contributions with that name 
      will be merged into a single one. All contributions with the same name must 
      have the same type (white, flicker). All contributions with the same name 
      are considered mutually exclusive. 

    Parameter *debug* sets the debug level. 
    >0 prints debug messages during processing.
    """

    def __init__(self, config, debug=0):
        self.cfg = config
        self.debug = debug

        # Translator from parameter flag name to integer value
        self.code2pflag = {}

        # Various data collected during processing
        self.data = {}

        # Source file name for each tag
        self.data["sources"] = {}

        # Credits for each tag
        self.data["credits"] = {}

        # Order in which sources were loaded (tags)
        self.data["sources_order"] = []

        # Compiled tree patches for each source tag
        self.data["tpatches"] = {}

        # Raw files, preprocessed files, and ASTs by tags
        self.data["raw"] = {}
        self.data["preproc"] = {}
        self.data["ast"] = {}
        self.data["source_length"] = {}

        # State definitions, the ones that were not ignored
        # State index for key, tuple (name, prefix) for value
        self.data["state_defs"] = {}
        
        # Ignored states definitions
        # State index for key, tuple (name, prefix) for value
        self.data["ignored_states"] = {}
        
        # Name of state field in instance structure
        self.data["state_field_name"] = {}

        # Instance name field in instance structure
        self.data["instance_name_field_name"] = {}

        # Set of terminal fields (external voltage nodes)
        self.data["terminal_fields"] = set()

        # Dictionary for translating voltage node fields 
        # (terminals and internal voltage nodes) to Verilog-A node names
        self.data["node_field_to_va"] = {}

        # Dictionary of internal flow node fields
        # Key is the instance struct member holding the flow node index.
        # Value is a pair (list) of instance struct members of the two nodes
        # defining the branch that corresponds to the flow represented 
        # by the flow node. The pair can be
        # (node, None) for branches between a node and the ground and 
        # (nodep, noden) for branches between two nodes. 
        self.data["flow_node_fields"] = {}

        # Instance and model parameter table obtained from SPICE3 sources
        self.data["iptab"] = []
        self.data["mptab"] = []

        # Instance/model name and code to parameter table index converters
        self.data["icode2index"] = {}
        self.data["iname2index"] = {}
        self.data["mcode2index"] = {}
        self.data["mname2index"] = {}

        # Instance and model principal parameter index
        self.data["pp_model"] = None
        self.data["pp_instance"] = None

        # Matrix entries, dictionary of the form
        # matrix_entry_field : (node1_field, node2_field)
        # Node fields can correspond to voltage or flow nodes
        self.data["matrix_entries"] = {}

        # cp_ variables accessed via cp_getvar() and encountered during conversion
        # Set with entries of the form (cp variable name, C namespace). 
        # Translation of cp variable names is in the cfg["cp_var_translate"] dictionary 
        # or in the corresponding C namespace if not given in the former structure. 
        self.data["cp_vars"] = set()

        # Set of ckt structure fields that were encountered and translated
        # Each field is a pair (field name, C namespace)
        # Firlds that are not stored in a variable have None namespace
        self.data["ckt_members"] = set()

        # List of function definitions that will be dumped
        # Each definition is a tuple with following entries
        # * definition AST
        # * list of local variable declarations, of which each is a pair of the form
        #   * name
        #   * C type
        self.data["func_defs"] = []

        # Paths to dumped files
        self.data["dumped_files"] = []

        # Model stats
        self.data["stats"] = {}

        # C namespaces - a dictionary with namespace name as key
        # Value is another a dictionary. This time value name is the key while  
        # the value is a dictionary whose members depend on the namespace. 
        # Value name is a string. For local variables the value name is a tuple 
        # of the form (name, index). Value dictionaries depend on the 
        # namespace, but they all have the 'type' member which can be 
        # 'int', 'double', 'node'. Mapped C namespace members also have the 
        # 'vaname' member that specifies the corresponding Verilog-A name. 
        # If variable is a 1-D array, 'dim' specifies its size. 
        # Higher diemnsional arrays are not supported. 
        # The 'init' member can be specified for local variables to set 
        # the value (raw string) to which the variable is initialized. 
        # The 'nuse' member specifies the initial number of uses for this 
        # entry. Set to 1 to prevent removal of grafted entries that 
        # appear only in verbatim code. 
        # For arrays this is a list of strings. 
        # Reserved C namespaces 
        #   const    .. global constants
        #   lconst   .. load function constants (updated before each load)
        #   node     .. instance nodes (terminals and internals)
        #   inst     .. instance structure
        #   mod      .. model structure
        #   ipar     .. instance parameters
        #   mpar     .. model parameters
        #   state    .. state names
        #   setup    .. setup function local variables
        #   temp     .. temp function local variables
        #   load     .. load function local variables
        #   noise    .. noise function local variables
        self.cname = {
            'const': {}, 
            'lconst': {}, 
            'node': {}, 
            'ipar': {}, 
            'mpar': {}, 
            'inst': {}, 
            'mod': {}, 
            'state': {}, 
            'setup': {}, 
            'temp': {}, 
            'load': {}, 
            'noise': {}, 
        }

        # The 'verbatim' field of a constant holds code that computes it. 
        # If the value of this field is None the constant is assumed to be 
        # declared as part of data["constants_code"]. 

        # Name disambiguation prefixes for C namespaces
        # For inst and mod these are the defaults that can be overridden 
        # in config under "structures". 
        self.prefix = {
            'const': 'VACONST', 
            'lconst': 'lc', 
            'inst': 'i', 
            'mod': 'm', 
            'state': 's', 
            'setup': 'setup', 
            'temp': 'temp', 
            'load': 'load', 
            'noise': 'noise', 
        }

        # A dictionary for assigning occurrence indices. 
        # Key is a pair of the form (cname,name). Value is the 
        # Highest index assigned up to now to name in namespace cname. 
        self.oindex = {}

        # Verilog-A namespace - each value is a tuple of the form
        # (C namespace, C name) while its key is the Verilog-A name. 
        # There is one namespace for each file (load, temp, ...) for local variables. 
        # variable occurrence index is local to a file. 
        # Conflicting local variables are renamed into 
        # <C namespace prefix><occurrence index>_<C name>. 
        self.vanames = {}

        # Translator of eliminated cname entries
        # Keys are tuples (cname, key) of eliminated entries, 
        # values are replacements in form of (cname, key). 
        self.cname_replacements = {}

        # Translator of eliminated given flags
        # Same key, value meaning as for cname_replacements
        self.cname_replacements_flags = {}
        
        # Initialize distiller
        self._prepare_basics()
