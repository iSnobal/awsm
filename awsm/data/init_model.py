import logging

import netCDF4 as nc
import numpy as np
import xarray as xr

from awsm.interface.pysnobal_output import INITIAL_STATE_VARIABLES
from awsm.interface.pysnobal_zarr import ZarrOutput

C_TO_K = 273.16
FREEZE = C_TO_K

"""
Outline

-get_init_file:
    --reads in the specific init file and stores init fields in dictionary
    --if no file then make the necessary 0 start file

-write_init:
    --make the needed file or datatype to init the runs
    --if isnobal then write the file or just pass the fp if input was pw init
    --make init dictionary to pass to any pysnobal

-make_backup:
    -- backup init state in netcdf file

"""


class ModelInit:
    """
    Class for initializing snow model. Only runs if a model is specified
    in the AWSM config.

    Attributes:
        init:       Dictionary of init fields
        fp_init:    File pointer if iSnobal init file


    """

    def __init__(self, cfg, topo, path_output, start_date):
        """
        Args:
            cfg:            AWSM config dictionary
            topo:           AWSM topo class
            path_output:         run<date> directory
            start_date:     AWSM start date

        """

        self._logger = logging.getLogger(__name__)
        self.topo = topo
        self.start_date = start_date

        # get parameters from awsm
        self.init_file = cfg["files"]["init_file"]
        self.init_type = cfg["files"]["init_type"]

        # type of model run
        self.model_type = cfg["awsm master"]["model_type"]
        # paths
        self.path_output = path_output

        # dictionary to store init data
        self.init = {}
        self.init["x"] = self.topo.x
        self.init["y"] = self.topo.y
        self.init["mask"] = self.topo.mask
        self.init["z_0"] = self.topo.roughness
        self.init["elevation"] = self.topo.dem
        # read in the init file
        self.get_init_file()

        for key in self.init.keys():
            self.init[key] = self.init[key].astype(np.float64)

        if self.model_type in ["ipysnobal"]:
            # convert temperatures to K
            self.init["T_s"] += FREEZE
            self.init["T_s_0"] += FREEZE
            if "T_s_l" in self.init:
                self.init["T_s_l"] += FREEZE

    def get_init_file(self) -> None:
        """
        Set the initial snow state from the init file of the configured type,
        or a zero state when no init file is given.
        """
        # if we have no init info, make zero init
        if self.init_file is None:
            self.get_zero_init()
            return

        self._logger.info(f"Using {self.init_file} to build model init state.")

        if self.init_type == "netcdf":
            self.get_netcdf()
            return

        if self.init_type == "netcdf_out":
            init_data = self.get_netcdf_out()
        elif self.init_type == ZarrOutput.INIT_TYPE:
            init_data = self.set_zarr_init()

        self._logger.info(
            f"Initializing PySnobal with state from {init_data.time.values!s}"
        )

    def get_zero_init(self) -> None:
        """
        Initialize the snow state with zero mass and a cold snowpack.

        Sets snow thickness, density, and liquid-water saturation to zero.
        Snow temperatures are initialized to -75 C.
        """
        self._logger.info("No init file given, using zero fields")

        zero = np.full(self.topo.mask.shape, 0.0)
        cold = np.full(self.topo.mask.shape, -75.0)
        self.set_output_init(
            {
                "thickness": zero,
                "snow_density": zero,
                "temp_surf": cold,
                "temp_lower": cold,
                "temp_snowcover": cold,
                "water_saturation": zero,
            }
        )

    def get_netcdf(self):
        """
        Get init fields from netcdf init file
        """
        i = nc.Dataset(self.init_file, "r")
        i.set_always_mask(False)

        # All other variables will be assumed zero if not present
        all_zeros = np.zeros_like(self.init["elevation"])
        flds = ["z_s", "rho", "T_s_0", "T_s", "h2o_sat", "T_s_l"]

        if len(i.variables["time"][:]) > 1:
            self._logger.warning(
                "More than one time step found in the init file, using first index"
            )

        for f in flds:
            # if i.variables.has_key(f):
            if f in i.variables:
                # read in the variables
                self.init[f] = i.variables[f][0, :]
            else:
                # default is set to zeros
                self.init[f] = all_zeros

        i.close()

    def get_netcdf_out(self) -> xr.Dataset:
        """
        Get init fields from output netcdf for the closest date within
        24 hours of the start date

        Returns
        -------
        xarray.Dataset
            Snow state at the selected time.
        """

        with xr.open_dataset(self.init_file) as ds:
            init_data = ds.sel(
                time=self.start_date.replace(tzinfo=None),
                method="nearest",
            ).load()
        time_diff = self.start_date.tz_localize(None) - init_data.time.values

        if (
            time_diff.total_seconds() < 0
            or time_diff.total_seconds() > 24 * 3600
        ):
            self._logger.error(
                "No time in restart file that is within a day of restart time"
            )

        self.set_output_init(init_data)

        return init_data

    def set_zarr_init(self) -> xr.Dataset:
        """
        Set initialization fields from the snow state one hour before the
        start date.

        Returns
        -------
        xarray.Dataset
            Snow state one hour before the start date.
        """
        init_data = ZarrOutput.get_previous_state(
            self.init_file,
            self.start_date,
        )

        self.set_output_init(init_data)

        return init_data

    def set_output_init(self, init_data: xr.Dataset | dict) -> None:
        """
        Map output snow-state variables to model initialization fields.

        Parameters
        ----------
        init_data : xarray.Dataset or dict
            Snow state keyed by output variable name
        """
        if not isinstance(init_data, dict):
            init_data = {
                name: init_data[name].values for name in init_data.variables
            }

        for output_name, model_name in INITIAL_STATE_VARIABLES.items():
            self.init[model_name] = init_data[output_name]
