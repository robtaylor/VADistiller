from . import m_loading, m_basics, m_structs, m_params, m_vans
from . import m_setup, m_temp, m_load, m_noise, m_xlat, m_msgs
from . import m_output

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
    m_output.VAOutputMixin
):
    """
    Main Verilog-A Distiller class.  

    Config is a dictionary with following members:
    
    Generic config
    * comments .. comments to add in the file header
    * style .. 'ngspice' or 'spice3'
    * sources .. path to spice sources
    * devices_directory .. path relative to sources where SPICE3 device sources are located
    * output_directories .. list of paths where to store Verilog-A modules
      If some path does not exist it is not created. 
    * version .. version string of the device sources, if not given 
      'git describe --tags' is used on the sources directory
    * fake_libc .. location of the pycparser fake libc file. Under Debian usually 
      '/usr/share/python3-pycparser/fake_libc_include'
    * header_path .. list of paths to extra include files. Relative to sources. 
    * defines .. dictionary of (macro: definition) pairs that are passed to 
      the C preprocessor (-D option). 
    * genmodel_struct .. name of the GENmodel SPICE3 struct
    * geninstance_struct .. name of the GENinstance SPICE3 struct 
    * initial_if_folding .. dictionary of values used for initial if folding
    * cp_var_translate .. translation of SPICE3 cp_ variables to $simparam names
    * ckt_member_translate .. translation of ckt structure members into $simparam names 
      Values in the dictionary are strings holding Verilog-A expressions. 
      C AST IDs will be abused for storing these strings in the AST. 
    
    Device-specific config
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
    * model_struct .. model structure name
    * instance_struct .. instance structure name
    * model_params_table .. model parameter table name
    * instance_params_table .. instance parameter table name
    * states_ignore .. list of compiled regexps that match state names of states to ignore
    * instance_params_rename .. dictionary specifying new names for instance parameters
    * model_params_rename .. dictionary specifying new names for model parameters 
    * instance_params_ignore .. list of compiled regexps matching names
      of instance parameters to ignore
    * model_params_ignore .. same as previous, this time for instance params
    * multiplier_parameter .. multiplier instance parameter name
    * instance_fields_ignore .. list of compiled regexps matching names 
      of instance struct fields to ignore
    * model_fields_ignore .. same as previous, this time for model params
    * graft_model_fields .. list of model struct fields to graft
      A list of tuples with members
      * type name (int, double)
      * field name
    * graft_instance_fields" .. same as previous, this time for instance struct fields
    * graft_model_params .. a list of instance parameters to graft
      A list of tuples with the following members:
      * name
      * description
      * c type (int, double)
      * field name
      * given_flag field name
      * value_var name
      * object_var name
      * compiled parameter assignment script
    * graft_instance_params .. same as previous, this time for instance parameters
    * instance_param_write_func .. name of instance parameter setter function
    * model_param_write_func .. name of model parameter setter function
    * instance_param_read_func .. name of instance parameter getter function
    * model_param_read_func .. name of model parameter getter function
    * setup_func .. name of setup function
    * output_va_fragments .. dictionary with identifier names and corresponding 
      Verilog-A fragments that will replace them
    * va_code .. custom Verilog-A code dumped after sections of converted C code
      The following keys are recognized. 
      * devsetup .. after <dev>setup.c code
      * devtemp  .. after <dev>temp.c code
      * devload  .. after <dev>load.c code
      * devnoise .. after <dev>noise.c code
    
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

        # cp_ variables accessed via cp_getvar()
        # Dictionary with entries of the form cp_ variable name : default value
        # Translation of cp_variable names to $simparam names is in 
        # cfg["cp_var_translate"] dictionary. 
        self.data["cp_vars"] = {}

        # Set of ckt structure fields that were encountered and translated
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

        # C namespaces - a dictionary with namespace name as key
        # Value is another a dictionary. This time value name is the key while  
        # the value is a dictionary whose members depend on the namespace. 
        # Value name is a string. For local variables the value name is a tuple 
        # of the form (name, block index). Value dictionaries depend on the 
        # namespace, but they all have the 'type' member which can be 
        # 'int', 'double', 'node'. Mapped C namespace members also have the 
        # 'vaname' member that specifies the corresponding Verilog-A name. 
        # C namespaces 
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

        # Name disambiguation prefixes for C namespaces
        self.prefix = {
            'inst': 'i', 
            'mod': 'm', 
            'state': 's', 
            'setup': 'setup', 
            'temp': 'temp', 
            'load': 'load', 
            'noise': 'noise', 
        }

        # Verilog-A namespace - each value is a tuple of the form
        # (C namespace, C name) while its key is the Verilog-A name. 
        # There is one namespace for each file (load, temp, ...) for local variables. 
        # Block count is local to a file. 
        # Conflicting local variables are renamed into 
        # <C namespace prefix><block index>_<C name>. 
        self.vanames = {}
        
        # Initialize distiller
        self._prepare_basics()
