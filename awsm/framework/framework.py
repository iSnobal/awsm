import logging
import os
import sys
from collections.abc import KeysView
from datetime import datetime
from types import TracebackType
from typing import Self

import netCDF4 as nc
import numpy as np
import pandas as pd
import pytz
import smrf
from inicheck.config import MasterConfig, UserConfig
from inicheck.output import generate_config, print_config_report
from inicheck.tools import check_config, get_user_config
from smrf.framework import logger
from smrf.output.output_netcdf import OutputNetcdf
from smrf.utils import utils

from awsm.data.init_model import ModelInit
from awsm.framework import ascii_art
from awsm.interface.ipysnobal import PySnobal
from awsm.interface.pysnobal_zarr import ZarrOutput
from awsm.interface.smrf_connector import SMRFConnector


class AWSM:
    DATE_FOLDER_FORMAT = "%Y%m%d"
    # Surface roughness in meters when the topo has none
    DEFAULT_SURFACE_ROUGHNESS = 0.005

    def __init__(self, config: str | UserConfig) -> None:
        """
        Set up a run from the config.

        Parameters
        ----------
        config : str or UserConfig
            Path to the config file or the inicheck config.
        """
        self.read_config(config)
        self.parse_time()
        self.parse_folder_structure()
        self.create_log()
        self.prepare_output()
        self.parse_model_settings()
        self.parse_update_with_lidar()
        self.load_topo()
        self.backup_config()

        self.smrf_connector = SMRFConnector(self)

        # if we have a model, initialize it
        if self.model_type is not None:
            self.model_init = ModelInit(
                self.config, self.topo, self.path_output, self.start_date
            )

    @property
    def awsm_config_sections(self) -> KeysView[str]:
        """
        Section names of the AWSM config
        """
        return MasterConfig(modules="awsm").cfg.keys()

    def read_config(self, config: str | UserConfig) -> None:
        """
        Read and check the user config file (.ini)

        Parameters
        ----------
        config : str or UserConfig
            Path to the config file or the inicheck config.

        Raises
        ------
        TypeError
            If the config is neither a path nor a UserConfig.
        """
        if isinstance(config, str):
            self.ucfg = get_user_config(config, modules=["smrf", "awsm"])

        elif isinstance(config, UserConfig):
            self.ucfg = config

        else:
            raise TypeError(
                "Config passed to AWSM is neither file name nor UserConfig instance"
            )

        warnings, errors = check_config(self.ucfg)
        if len(errors) > 0:
            print_config_report(warnings, errors)
            print("Errors in the config file. See configuration status report above.")
            sys.exit()

        self.config = self.ucfg.cfg

    def parse_time(self) -> None:
        """
        Parse the time configuration
        """
        self.tzinfo = pytz.timezone(self.config["time"]["time_zone"])
        self.start_date = pd.Timestamp(
            self.config["time"]["start_date"], tz=self.tzinfo
        )
        self.end_date = pd.Timestamp(self.config["time"]["end_date"], tz=self.tzinfo)
        self.time_step = self.config["time"]["time_step"]

        # Water year hour of the start and end date
        self.start_wyhr = int(utils.water_day(self.start_date)[0] * 24)
        self.end_wyhr = int(utils.water_day(self.end_date)[0] * 24)

    def parse_folder_structure(self) -> None:
        """
        Parse the config to get the folder structure
        """
        water_year = utils.water_day(self.start_date)[1]
        self.path_wy = os.path.join(
            os.path.abspath(self.config["paths"]["path_dr"]),
            self.config["paths"]["basin"],
            f"wy{water_year}",
            self.config["paths"]["project_name"],
        )
        self.set_path_output()
        self.path_log = os.path.join(self.path_output, "logs")

    def set_path_output(self) -> None:
        """
        Set the output path from the folder date style
        """
        start = self.start_date.strftime(self.DATE_FOLDER_FORMAT)
        folder_date_style = self.config["paths"]["folder_date_style"]
        if folder_date_style == "day":
            self.folder_date_stamp = start
        else:
            end = self.end_date.strftime(self.DATE_FOLDER_FORMAT)
            self.folder_date_stamp = f"{start}_{end}"

        self.path_output = os.path.join(self.path_wy, f"run{self.folder_date_stamp}")

    def create_log(self) -> None:
        """
        Send the AWSM and SMRF loggers to the log file or the console.
        """
        logfile = None
        if self.config["awsm system"]["log_to_file"]:
            logfile = os.path.join(self.path_log, f"log_{self.folder_date_stamp}.out")

        self.config["awsm system"]["log_file"] = logfile
        logger.setup_logging(self.config["awsm system"], ("awsm", logger.SMRF_LOGGER))
        self._logger = logging.getLogger(__name__)

        self._logger.info(ascii_art.MOUNTAIN_SM)
        self._logger.info(ascii_art.TITLE_SM)

    def prepare_output(self) -> None:
        """
        Create the output directory and the project description
        """
        self._logger.info("AWSM creating directories")
        os.makedirs(self.path_output, exist_ok=True)

        fp_desc = os.path.join(self.path_wy, "projectDescription.txt")
        if not os.path.isfile(fp_desc):
            with open(fp_desc, "w") as f:
                f.write(self.config["paths"]["project_description"])
        else:
            self._logger.info("Description file already exists")

    def parse_model_settings(self) -> None:
        """
        Parse the config for the models set up to run with their settings
        """
        self.do_smrf = self.config["awsm master"]["run_smrf"]
        self.model_type = self.config["awsm master"]["model_type"]
        self.mask_isnobal = self.config["awsm master"]["mask_isnobal"]
        self.smrf_version = smrf.version.__version__

        # Time step mass thresholds for iSnobal
        self.mass_thresh = [
            self.config["grid"]["thresh_normal"],
            self.config["grid"]["thresh_medium"],
            self.config["grid"]["thresh_small"],
        ]
        self.active_layer = self.config["grid"]["active_layer"]

        # Set iSnobal threads and netCDF output compression threads
        self.ithreads = self.config["awsm system"]["ithreads"]
        OutputNetcdf.set_compression_threads(self.ithreads)

        self.ipy_init_type = self.config["files"]["init_type"]
        self.forcing_data_type = self.config.get("ipysnobal", {}).get(
            "forcing_data_type", {}
        )
        self.soil_temp = self.config["soil_temp"]["temp"]

        # iSnobal output
        self.output_freq = self.config["awsm system"]["output_frequency"]
        self.pysnobal_output_vars = [
            variable.lower() for variable in self.config["awsm system"]["variables"]
        ]

        # Output format and file names
        self.output_format = self.config["awsm system"]["output_format"]
        if self.output_format == ZarrOutput.OUTPUT_FORMAT:
            self.zarr_store = self.config["awsm system"]["zarr_store"]
        else:
            # Default to NetCDF
            self.snow_name = self.config["awsm system"]["snow_name"]
            self.em_name = self.config["awsm system"]["em_name"]

    def parse_update_with_lidar(self) -> None:
        """
        Parse the config for updating the snow depth from lidar flights
        """
        self.update_depth = self.config.get("update depth", {}).get("update", False)
        if self.update_depth:
            self.update_file = self.config["update depth"]["update_file"]
            self.update_buffer = self.config["update depth"]["buffer"]
            self.flight_numbers = self.config["update depth"]["flight_numbers"]

    def load_topo(self) -> None:
        """
        Load the topo and its surface roughness
        """
        self.topo = smrf.data.load_topo.Topo(self.config["topo"])

        if not self.mask_isnobal:
            self.topo.mask = np.ones_like(self.topo.dem)

        with nc.Dataset(self.config["topo"]["filename"], "r") as topo_file:
            topo_file.set_always_mask(False)

            if "roughness" in topo_file.variables:
                self.topo.roughness = topo_file.variables["roughness"][:].astype(
                    np.float64
                )
            else:
                self._logger.info(
                    "No surface roughness given in topo, "
                    f"setting to {self.DEFAULT_SURFACE_ROUGHNESS} m"
                )
                self.topo.roughness = np.full_like(
                    self.topo.dem, self.DEFAULT_SURFACE_ROUGHNESS, dtype=np.float64
                )

    def backup_config(self) -> None:
        """
        Write the full config to the output directory
        """
        config_backup_location = os.path.join(
            self.path_output, "awsm_config_backup.ini"
        )
        generate_config(self.ucfg, config_backup_location)

    def run_smrf(self) -> None:
        """
        Run SMRF through the
        :class:`~awsm.interface.smrf_connector.SMRFConnector`
        """
        self.smrf_connector.run_smrf()

    def run_ipysnobal(self) -> None:
        """
        Run PySnobal from previously run smrf forcing data
        """
        PySnobal(self).run_ipysnobal()

    def __enter__(self) -> Self:
        """
        Start timing the run
        """
        self.start_time = datetime.now()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """
        Provide some logging info about when AWSM was closed
        """

        end_time = datetime.now()
        self._logger.info(f"AWSM finished in: {end_time - self.start_time}")
        self._logger.info(f"AWSM closed --> {end_time}")


def run_awsm(config: str | UserConfig) -> None:
    """
    Run SMRF and the snow model as set in the config.

    Parameters
    ----------
    config : str or UserConfig
        Path to the config file or the inicheck config.
    """
    with AWSM(config) as a:
        if a.do_smrf:
            a.run_smrf()

        if a.model_type == "ipysnobal":
            a.run_ipysnobal()
