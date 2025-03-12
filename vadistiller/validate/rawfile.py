# SPDX-FileCopyrightText: 2025 Arpad Buermen
#
# SPDX-License-Identifier: AGPL-3.0-or-later

import numpy as np

__all__ = [ 'rawread' ]

# Max length of a line of data
BSIZE_SP = 512 

# Header entry names as bytes string literals
headerEntryNames = set([
    b'title', b'date', b'plotname', b'flags', b'no. variables',
    b'no. points', b'dimensions', b'command', b'option'
])

class RawFilePlot:
    """
    SPICE plot stored in memory. 

    Constructor arguments:
    * *header* .. header data in dictionary form
      * title .. title string
      * date  .. date string
      * plotname .. plot name string
      * flags .. flags string
      * names .. vector names list
    * *data* .. binary data as a 2D NumPy array
      First index is point index, second index is vector index. 
    * *sweeps* .. number of swept vectors 
      First *sweeps* vectors are used for splitting the vectors into
      a *sweeps*-dimensional sweep. 
      This argument makes sense only with VACASK-generated files. 

    Members:
    * segments .. holds the number of sweep segments
    """
    def __init__(self, header, data, sweeps=0):
        # Store in members
        self.title = header['title'].decode('ascii')
        self.date = header['date'].decode('ascii')
        self.plotname = header['plotname'].decode('ascii')
        self.flags = header['flags'].decode('ascii')
        self.names = header['varnames']
        self.data = data
        
        # Number of points, number of variables
        ndata, nvars = data.shape
        
        # Build name to index translator
        self.nameToIndex = { self.names[ii]: ii for ii in range(nvars) }

        # Split sweeps
        self.sweeps = sweeps
        if sweeps>0:
            # We have a sweep
            # Array of sweep point end indices
            allends = np.array([], dtype='int64')
            for ii in range(sweeps):
                # ii-th outermost sweep, get its variable values
                var = data[:,ii]
                # Find indices where var changes, get indices of points
                # where a swept value just changed (end indices)
                ends = (np.where(var[1:]!=var[:-1])[0]+1)
                # Last sweep segment ends at number of points
                ends = np.append(ends, ndata)
                # Add array of ends to allends 1D array
                allends = np.append(allends, ends)
            
            # Drop duplicates from allends array
            self.allends = np.unique(allends)

            # Sort allends array
            self.allends.sort()
            
            # Compute sweep segment beginnings, i.e. previous segment ends. 
            # Leading beginning is at 0. 
            self.allbegins = np.hstack([0, allends[:-1]]);

            # Number of sweep groups - number of sweep segments
            self.segments = self.allbegins.size
        else:
            # No sweep
            # One segment, begins at 0, ends at number of points
            self.allbegins = np.array([0], dtype='int64')
            self.allends = np.array([ndata], dtype='int64')
            self.segments = 1
    
    def __getitem__(self, key):
        """
        Definition of [*key*] operator. 

        The *key* can be either (sweep group number, vector)
        or just vector. Vector can be given by its name or index. 
        """
        if type(key) is tuple:
            # (segment, vector)
            segment, vec = key
            # Get segment beginning and end
            ii1 = self.allbegins[segment]
            ii2 = self.allends[segment]
        else:
            # vector
            # Begin at first point, end after last point
            ii1 = 0
            ii2 = self.data.shape[0]
            vec = key

        # Get vector index, if needed
        if type(vec) is str:
            vec = self.nameToIndex[vec]
        
        # Get vector data, indices from ii1 to ii2
        return self.data[ii1:ii2,vec]

    def sweepData(self, segment):
        """
        Get sweep segment information as a dictionary that 
        contains swept variables and their values (scalars). 

        *segment* is the index of the sweep segment.  
        """
        # Get index of sweep group beginning
        ii = self.allbegins[segment]
        
        # Prepare data dictionary
        data = {}
        # Fill it with swept variable values in form 
        #   name: value
        for jj in range(self.sweeps):
            data[self.names[jj]] = self.data[ii,jj]
        
        return data


class RawData:
    """
    A simple wrapper for all plots in a raw file. 

    Constructor arguments:
    * *plots* is a list of pairs of the form
      (header, NumPy array of data)
    """
    def __init__(self, plots):
        self.plots = plots
    
    def get(self, ndx=0, sweeps=0):
        """
        Retrieve *ndx*-th plot. By default the first plot is returned. 
        
        The first *sweeps* variables are treated as swept variables. 
        By default there are no sweeps. 

        Returns a RawFilePlot object. 
        """
        header, data = self.plots[ndx]
        return RawFilePlot(header, data, sweeps)
    

def rawread(fname):
    """
    SPICE raw file reader. Handles only binary files. 
    
    Name of the file to read is given by *fname*. 

    Returns a RawData object. 
    """
    # Example header of raw file
    # Title: rc band pass example circuit
    # Date: Sun Feb 21 11:29:14  2016
    # Plotname: AC Analysis
    # Flags: complex
    # No. Variables: 3
    # No. Points: 41
    # Variables:
    #         0       frequency       frequency       grid=3
    #         1       v(out)  voltage
    #         2       v(in)   voltage
    # Binary:
    
    # Open in binary mode (Windows)
    fp = open(fname, 'rb')
    plots = []
    header = {}
    while (True):
        # Read a line, split it at first colon
        try:
            splitLine = fp.readline(BSIZE_SP).split(b':', maxsplit=1)
        except:
            raise RuntimeError("Failed to read a line from file.")
        
        # A split line must have at least two entries
        if len(splitLine) == 2:
            # Extract known header entries
            if splitLine[0].lower() in headerEntryNames:
                header[splitLine[0].lower().decode('ascii')] = splitLine[1].strip()
            
            # Reached variable list
            if splitLine[0].lower() == b'variables':
                # Get 'no. variables' header entry, extract number of variables. 
                nvars = int(header['no. variables'])

                # Get 'np. points' header entry, extract number of points. 
                npoints = int(header['no. points'])

                # Write back as integers
                header['no. variables'] = nvars
                header['no. points'] = npoints

                # Prepare empty lists for variable names and units in header data
                header['varnames'] = []
                header['varunits'] = []

                # Collect as many lines as there are variables
                for ii in range(nvars):
                    # Get variable description, strip leading and trailing spaces
                    txt = fp.readline(BSIZE_SP).strip().decode('ascii')
                    # Split it at spaces, max 3 splits
                    varDesc = txt.split(maxsplit=3)

                    # A line has the following components (separated by space): 
                    #   index
                    #   name
                    #   units
                    #   optional extra data
                    
                    # Do we have extra data and is this data 'dims'
                    if (len(varDesc)>3 and 'dims' in varDesc[3]):
                        # Yes. We do not know how to handle plots with vectors of different length. Panic. 
                        raise NotImplementedError("Raw files with different length vectors are not supported.")
                    
                    # Check variable numbering, panic on mismatch
                    assert(ii == int(varDesc[0]))

                    # Get variable name and units, add to header data
                    header['varnames'].append(varDesc[1])
                    header['varunits'].append(varDesc[2])
                    
                    # TODO: get extra data like dims and handle it instead of panic

            
            if splitLine[0].lower() == b'binary':
                # Found binary data
                # Check for unpadded in flags header string
                if b'unpadded' in header['flags']:
                    # Panic, we do not support unpadded files. All vectors must be padded. 
                    raise NotImplementedError("Unpadded raw files are not supported.")
                
                # Read binary data, handle real and complex raw files
                # reshape it in npoints rows of nvars columns
                data = np.fromfile(
                    fp, 
                    dtype=np.complex128 if b'complex' in header['flags'] else np.float64, 
                    count=npoints*nvars
                ).reshape((npoints, nvars))
                
                # Append to list of plots. Each plot is a pair (header data, NumPy array of values)
                plots.append((header, data))
                
                # Read to the end of plot
                fp.readline() 

                # Reset header structure
                header = {}
            
            if splitLine[0].lower() == b'ascii':
                # Found ascii data, panic
                raise NotImplementedError("ASCII files are not supported.")
        
        else:
            # Header line does not have two parts. 
            # We reached the end of the file with (multiple) plot(s). 
            break

    return RawData(plots)

if __name__ == '__main__':
    from pprint import pprint
    plots = rawread('op1.raw')
    
    # First plot
    plot = plots.get(sweeps=1)

    # Column names for first plot
    print(plot.names)

    # Sweep segments
    print("Sweep segments:", plot.segments)
    for ii in range(plot.segments):
        # Print sweep data of ii-th sweep segment
        print(ii, plot.sweepData(ii))

    # First sweep segment, vector "2"	
    print("Group 0, node '2'", plot[0, "2"])
    
    # All points, vector "2"	
    print("All data, node '2'", plot["2"])

    # First sweep segment, vector with index 1
    print("Group 0, vector index 1", plot[0, 1])
    
    import matplotlib.pyplot as plt

    for ii in range(plot.segments):
        plt.plot(plot[ii, '2'], -plot[ii, 'v1:flow(br)'])
    
    plt.show()
    
