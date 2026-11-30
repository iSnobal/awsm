import logging
import os
import sys
from datetime import datetime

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
from awsm.interface.smrf_connector import SMRFConnector


class AWSM:
    DATE_FOLDER_FORMAT = "%Y%m%d"

    def __init__(self, config):
        """
        Initialize the model, read config file, start and end date, and logging
        Args:
            config: string path to the config file or inicheck UserConfig
                instance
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
    def awsm_config_sections(self):
        return MasterConfig(modules="awsm").cfg.keys()

    @property
    def smrf_config_sections(self):
        return MasterConfig(modules="smrf").cfg.keys()

    def read_config(self, config):
        if isinstance(config, str):
            if not os.path.isfile(config):
                raise Exception(f"Configuration file does not exist --> {config}")
            configFile = config

            try:
                combined_mcfg = MasterConfig(modules=["smrf", "awsm"])

                # Read in the original users config
                self.ucfg = get_user_config(configFile, mcfg=combined_mcfg)
                self.configFile = configFile

            except UnicodeDecodeError as e:
                print(e)
                raise Exception(
                    "The configuration file is not encoded in UTF-8, please change and retry"
                )

        elif isinstance(config, UserConfig):
            self.ucfg = config

        else:
            raise Exception(
                "Config passed to AWSM is neither file name nor UserConfig instance"
            )

        warnings, errors = check_config(self.ucfg)

        if len(errors) > 0:
            print_config_report(warnings, errors)
            print("Errors in the config file. See configuration status report above.")
            sys.exit()

        self.config = self.ucfg.cfg

    def parse_time(self):
        """
        Parse the time configuration
        """
        self.start_date = pd.to_datetime(self.config["time"]["start_date"])
        self.end_date = pd.to_datetime(self.config["time"]["end_date"])
        self.time_step = self.config["time"]["time_step"]
        self.tzinfo = pytz.timezone(self.config["time"]["time_zone"])

        # date to use for finding the water year
        self.start_date = self.start_date.replace(tzinfo=self.tzinfo)
        self.end_date = self.end_date.replace(tzinfo=self.tzinfo)

        # find water year hour of start and end date
        self.start_wyhr = int(utils.water_day(self.start_date)[0] * 24)
        self.end_wyhr = int(utils.water_day(self.end_date)[0] * 24)

    def parse_folder_structure(self) -> None:
        """
        Parse the config to get the folder structure
        """
        self.path_dr = os.path.abspath(self.config["paths"]["path_dr"])

        # setting to output in separate daily folders
        self.daily_folders = self.config["awsm system"]["daily_folders"]

        water_year = utils.water_day(self.start_date)[1]
        self.path_wy = os.path.join(
            self.path_dr,
            self.config["paths"]["basin"],
            f"wy{water_year}",
            self.config["paths"]["project_name"],
        )
        self.set_path_output()
        self.path_log = os.path.join(self.path_output, "logs")

        # name of temporary smrf file to write out
        self.smrfini = os.path.join(self.path_wy, "tmp_smrf_config.ini")
        self.forecastini = os.path.join(self.path_wy, "tmp_smrf_forecast_config.ini")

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

        # options for masking isnobal
        self.mask_isnobal = self.config["awsm master"]["mask_isnobal"]

        # store smrf version if running smrf
        self.smrf_version = smrf.version.__version__

        # Time step mass thresholds for iSnobal
        self.mass_thresh = []
        self.mass_thresh.append(self.config["grid"]["thresh_normal"])
        self.mass_thresh.append(self.config["grid"]["thresh_medium"])
        self.mass_thresh.append(self.config["grid"]["thresh_small"])

        # threads for running iSnobal
        self.ithreads = self.config["awsm system"]["ithreads"]

        # Number of threads to use for compression of netCDF files
        OutputNetcdf.set_compression_threads(self.ithreads)

        # ipysnobal parameters
        self.ipy_threads = self.ithreads
        self.ipy_init_type = self.config["files"]["init_type"]
        self.forcing_data_type = self.config.get("ipysnobal", {}).get(
            "forcing_data_type", {}
        )
        # how often to save output form iSnobal
        self.output_freq = self.config["awsm system"]["output_frequency"]

        # pysnobal output variables
        self.pysnobal_output_vars = self.config["awsm system"]["variables"]
        self.pysnobal_output_vars = [wrd.lower() for wrd in self.pysnobal_output_vars]
        # snow and emname
        self.snow_name = self.config["awsm system"]["snow_name"]
        self.em_name = self.config["awsm system"]["em_name"]
        # iSnobal active layer
        self.active_layer = self.config["grid"]["active_layer"]

        self.soil_temp = self.config["soil_temp"]["temp"]

    def parse_update_with_lidar(self) -> None:
        """
        Parse the config for updating the snow depth from lidar flights
        """
        self.update_depth = self.config.get("update depth", {}).get("update", False)
        if self.update_depth:
            self.update_file = self.config["update depth"]["update_file"]
            self.update_buffer = self.config["update depth"]["buffer"]
            self.flight_numbers = self.config["update depth"]["flight_numbers"]

    def load_topo(self):
        self.topo = smrf.data.load_topo.Topo(self.config["topo"])

        if not self.mask_isnobal:
            self.topo.mask = np.ones_like(self.topo.dem)

        # see if roughness is in the topo
        f = nc.Dataset(self.config["topo"]["filename"], "r")
        f.set_always_mask(False)
        if "roughness" not in f.variables.keys():
            self._logger.warning("No surface roughness given in topo, setting to 5mm")
            self.topo.roughness = 0.005 * np.ones_like(self.topo.dem)
        else:
            self.topo.roughness = f.variables["roughness"][:].astype(np.float64)

        f.close()

    def backup_config(self) -> None:
        """
        Write the full config to the output directory
        """
        config_backup_location = os.path.join(
            self.path_output, "awsm_config_backup.ini"
        )
        generate_config(self.ucfg, config_backup_location)

    def run_smrf(self):
        """
        Run smrf through the :mod: `awsm.smrf_connector.SMRFConnector`
        """

        self.smrf_connector.run_smrf()

    def run_ipysnobal(self):
        """
        Run PySnobal from previously run smrf forcing data
        """
        PySnobal(self).run_ipysnobal()

    def __enter__(self):
        self.start_time = datetime.now()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """
        Provide some logging info about when AWSM was closed
        """

        self._logger.info(f"AWSM finished in: {datetime.now() - self.start_time}")
        self._logger.info("AWSM closed --> %s" % datetime.now())


def run_awsm(config):
    """
    Function that runs awsm how it should be operate for full runs.

    Args:
        config: string path to the config file or inicheck UserConfig instance
        testing: only to be used with unittests, if True will convert SMRF data
            from to 32-bit then 64-bit to mimic writing the data to a
            netcdf. This enables a single set of gold files.
    """
    with AWSM(config) as a:
        if a.do_smrf:
            a.run_smrf()

        if a.model_type == "ipysnobal":
            a.run_ipysnobal()
