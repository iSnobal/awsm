import os
from copy import copy
from datetime import datetime
from pathlib import Path

import netCDF4 as nc
import numpy as np
from smrf.output.output_netcdf import OutputNetcdf
from smrf.utils.spatialnc import add_proj, add_proj_from_file

from awsm.interface.pysnobal_output import (
    EM_VARIABLES,
    SNOW_VARIABLES,
    VARIABLE_DTYPE,
    X_ATTRIBUTES,
    Y_ATTRIBUTES,
)
from awsm.interface.pysnobal_zarr import ZarrOutput

C_TO_K = 273.16
FREEZE = C_TO_K


# Kelvin to Celsius
def K_TO_C(x):
    return x - FREEZE


def create_netCDF(
    filename: Path, start_date: datetime, init: dict, myawsm
) -> nc.Dataset:
    """
    Create a new netCDF output file, removing any existing with the same name.
    This adds all required dimensions for the file, including x, y, and time.

    Parameters
    ----------
    filename : Path
        Full path of the output file including the name
    start_date : datetime
        Start date of written data
    init : dict
        X and Y dimensions
    myawsm : AWSM
        AWSM instance object

    Returns
    -------
    nc.Dataset
        Create file in open state
    """
    if os.path.isfile(filename):
        myawsm._logger.warning(f"Removing existing {filename} file")
        os.remove(filename)

    netcdf_file = nc.Dataset(filename, "w")

    # Create the dimensions
    netcdf_file.createDimension("time", None)
    netcdf_file.createDimension("y", len(init["y"]))
    netcdf_file.createDimension("x", len(init["x"]))

    # Variables for dimensions
    time = netcdf_file.createVariable(
        "time",
        VARIABLE_DTYPE,
        OutputNetcdf.DIMENSIONS[0],
        **OutputNetcdf.COORD_COMPRESSION,
    )
    y = netcdf_file.createVariable(
        "y",
        VARIABLE_DTYPE,
        OutputNetcdf.DIMENSIONS[1],
        **OutputNetcdf.COORD_COMPRESSION,
    )
    x = netcdf_file.createVariable(
        "x",
        VARIABLE_DTYPE,
        OutputNetcdf.DIMENSIONS[2],
        **OutputNetcdf.COORD_COMPRESSION,
    )

    time.units = "hours since %s" % start_date.tz_localize(None)
    time.time_zone = str(myawsm.tzinfo).lower()
    time.calendar = "standard"

    for name, value in X_ATTRIBUTES.items():
        setattr(x, name, value)
    for name, value in Y_ATTRIBUTES.items():
        setattr(y, name, value)

    netcdf_file.variables["x"][:] = init["x"]
    netcdf_file.variables["y"][:] = init["y"]

    return netcdf_file


def create_variables(netcdf_file: nc.Dataset, variables: dict, myawsm):
    """
    Create NetCDF variables with units and description

    Parameters
    ----------
    netcdf_file : nc.Dataset
        File to add variables to
    variables : dict
        Variable information. Needs keys for name, units ,and description
    myawsm : AWSM
        AWSM instance
    """
    for index, variable in enumerate(variables["name"]):
        # check to see if in output variables
        if variable.lower() in myawsm.pysnobal_output_vars:
            nc_variable = netcdf_file.createVariable(
                variable,
                VARIABLE_DTYPE,
                OutputNetcdf.DIMENSIONS,
                **OutputNetcdf.COMPRESSION,
                least_significant_digit=OutputNetcdf.LEAST_SIGNIFICANT_DIGITS,
            )
            nc_variable.units = variables["units"][index]
            nc_variable.description = variables["description"][index]


def output_files(options, init, start_date, myawsm):
    """
    Create the PySnobal output, either the snow and em netCDF files or
    the Zarr repository

    Args:
        options:     dictionary of Snobal options
        init:        dictionary of Snobal initialization images
        start_date:  date for time units in files
        myawsm:      awsm class

    """
    if myawsm.output_format == ZarrOutput.OUTPUT_FORMAT:
        zarr_output = ZarrOutput(
            init,
            start_date,
            myawsm,
        ).create()
        options["output"]["zarr"] = zarr_output
        return

    # ------------------------------------------------------------------------
    # EM netCDF
    em_variables = {
        "name": list(EM_VARIABLES),
        "units": [spec.units for spec in EM_VARIABLES.values()],
        "description": [
            spec.description for spec in EM_VARIABLES.values()
        ],
    }

    file_path = os.path.join(options["output"]["location"], myawsm.em_name + ".nc")
    em = create_netCDF(file_path, start_date, init, myawsm)
    create_variables(em, em_variables, myawsm)

    em = add_proj(em, add_proj_from_file(myawsm.topo.topoConfig["filename"]))

    options["output"]["em"] = em

    # ------------------------------------------------------------------------
    # SNOW netCDF

    snow_variables = {
        "name": list(SNOW_VARIABLES),
        "units": [spec.units for spec in SNOW_VARIABLES.values()],
        "description": [
            spec.description for spec in SNOW_VARIABLES.values()
        ],
    }

    file_path = os.path.join(options["output"]["location"], myawsm.snow_name + ".nc")
    snow = create_netCDF(file_path, start_date, init, myawsm)
    create_variables(snow, snow_variables, myawsm)

    snow = add_proj(snow, add_proj_from_file(myawsm.topo.topoConfig["filename"]))

    options["output"]["snow"] = snow


def output_timestep(s, tstep, options, output_vars):
    """
    Output the model results for the current time step

    Args:
        s:       dictionary of output variable numpy arrays
        tstep:   datetime time step
        options: dictionary of Snobal options

    """

    em = {
        name: copy(s[spec.model_name])
        for name, spec in EM_VARIABLES.items()
    }
    snow = {
        name: copy(s[spec.model_name])
        for name, spec in SNOW_VARIABLES.items()
    }

    # convert from K to C
    snow["temp_snowcover"] -= FREEZE
    snow["temp_surf"] -= FREEZE
    snow["temp_lower"] -= FREEZE

    if "zarr" in options["output"]:
        options["output"]["zarr"].append(snow, em, tstep)
        return

    times = options["output"]["snow"].variables["time"]
    # offset to match same convention as iSnobal
    # tstep -= pd.to_timedelta(1, unit='h')                                 # pk commented this out. correct me if i'm wrong 2022 10 19
    t = nc.date2num(tstep.replace(tzinfo=None), times.units, times.calendar)

    if len(times) != 0:
        index = np.where(times[:] == t)[0]
        if index.size == 0:
            index = len(times)
        else:
            index = index[0]
    else:
        index = len(times)

    # Insert the time
    options["output"]["snow"].variables["time"][index] = t
    options["output"]["em"].variables["time"][index] = t

    # insert the data
    for key in EM_VARIABLES:
        if key.lower() in output_vars:
            options["output"]["em"].variables[key][index, :] = em[key]
    for key in SNOW_VARIABLES:
        if key.lower() in output_vars:
            options["output"]["snow"].variables[key][index, :] = snow[key]
