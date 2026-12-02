import argparse
import copy
import os
import sys

import pandas as pd
from inicheck.tools import UserConfig, get_user_config

from awsm.framework.config import (
    CORE_CONFIG_MODULES,
    apply_overrides,
    run_folder,
    water_year_folder,
)
from awsm.framework.framework import run_awsm
from awsm.interface.pysnobal_output import (
    NETCDF_OUT_INIT_TYPE,
)
from awsm.interface.pysnobal_zarr import ZarrOutput

DATE_FORMAT = '%Y%m%d'
DATE_TIME_FORMAT = '%Y-%m-%d %H:%M'
DAY_HOURS = pd.to_timedelta(23, unit='h')


def previous_day_overrides(
    config: UserConfig,
    start_date: pd.Timestamp | None,
) -> dict:
    """
    Get the snow state and storm days from the previous day output to
    continue the model run. Without a start date, the run starts without
    them.

    Parameters
    ----------
    config : UserConfig
        Parsed user config holding path information
    start_date : pd.Timestamp or None
        Start of the day to continue, or None to start without the previous
        day

    Returns
    -------
    dict
        Config values by section and item
    """
    if start_date is None:
        return {
            "files": {"init_type": None, "init_file": None},
            "precip": {"storm_days_restart": None},
        }

    prev_day = start_date - pd.to_timedelta(1, unit="D")
    previous_output = run_folder(config.cfg, prev_day, prev_day + DAY_HOURS)

    # Snow state variables
    awsm_system = config.cfg["awsm system"]
    if awsm_system["output_format"] == ZarrOutput.OUTPUT_FORMAT:
        files = {
            "init_type": ZarrOutput.INIT_TYPE,
            "init_file": os.path.join(
                water_year_folder(config.cfg, prev_day),
                awsm_system["zarr_store"],
            ),
        }
    else:
        files = {
            "init_type": NETCDF_OUT_INIT_TYPE,
            "init_file": os.path.join(previous_output, "snow.nc"),
        }

    return {
        "files": files,
        # Snowfall days
        "precip": {
            "storm_days_restart": os.path.join(previous_output, "storm_days.nc")
        },
    }


def parse_config(config_file: str) -> UserConfig:
    """
    Create config instance and parse all values for AWSM and SMRF

    Parameters
    ----------
    config_file : str
        Full path to .ini file

    Returns
    -------
    UserConfig
        Parsed user config (.ini file) to use for the model run
    """
    return get_user_config(config_file, modules=CORE_CONFIG_MODULES)


def single_day_overrides(start_date: pd.Timestamp) -> dict:
    """
    Get the start and end date for a single day run

    Parameters
    ----------
    start_date : pd.Timestamp
        Day to run

    Returns
    -------
    dict
        Config values by section and item
    """
    return {
        "time": {
            "start_date": start_date.strftime(DATE_TIME_FORMAT),
            "end_date": (start_date + DAY_HOURS).strftime(DATE_TIME_FORMAT),
        }
    }


def mod_config(
    config_file: str,
    start_date: str,
    no_previous: bool,
    threshold: bool,
    medium_threshold: int,
) -> UserConfig:
    """
    Modify the configuration file to run for a single day

    Parameters
    ----------
    config_file : str
        Full path to .ini file
    start_date : str
        Day to run
    no_previous : bool
        Should the previous day be used to initialize the model
    threshold : bool
        Run model with different mass threshold
    medium_threshold : int
        Medium mass threshold value

    Returns
    -------
    UserConfig
        Updated config to use for the model run
    """
    config = parse_config(config_file)
    start_date = pd.Timestamp(start_date)

    overrides = single_day_overrides(start_date)

    if no_previous:
        # Run without initialization from previous day
        overrides |= previous_day_overrides(config, None)
    else:
        overrides |= previous_day_overrides(config, start_date)

    if threshold:
        overrides["grid"] = {"thresh_medium": medium_threshold}
        print(
            f"** Running model with medium mass threshold of: {medium_threshold}"
        )
        # No need to run SMRF again when changing the mass threshold for iSnobal
        overrides["awsm master"] = {"run_smrf": False}

        output_format = config.cfg["awsm system"]["output_format"]
        if output_format != ZarrOutput.OUTPUT_FORMAT:
            current_day_output = run_folder(
                config.cfg, start_date, start_date + DAY_HOURS
            )
            snow_nc = os.path.join(current_day_output, 'snow.nc')
            if os.path.exists(snow_nc):
                os.remove(snow_nc)

            em_nc = os.path.join(current_day_output, 'em.nc')
            if os.path.exists(em_nc):
                os.remove(em_nc)

    return apply_overrides(config, overrides)


def run_awsm_daily(config_file: str, no_previous: bool = False):
    """
    Executes AWSM over a specified date range from the config file.

    Arguments
    ----------
        config_file:
            Path to the configuration file.
        no_previous:
            User-specified flag for whether the first day should use a model state for the preceding day
    """
    config = parse_config(config_file)
    first_day = True

    # Days to loop over
    start_day = pd.to_datetime(
        config.cfg['time']['start_date'], format=DATE_FORMAT
    )
    end_day = pd.to_datetime(
        config.cfg['time']['end_date'], format=DATE_FORMAT
    )

    # Daily runs
    while start_day <= end_day:
        new_config = copy.deepcopy(config)
        overrides = single_day_overrides(start_day)

        if first_day and no_previous:
            overrides |= previous_day_overrides(new_config, None)
        else:
            overrides |= previous_day_overrides(new_config, start_day)

        new_config = apply_overrides(new_config, overrides)

        # Run awsm for the day
        run_awsm(new_config)

        start_day += pd.to_timedelta(1, unit='D')
        first_day = False


def parse_arguments(args=None):
    args = sys.argv[1:] if args is None else args

    parser = argparse.ArgumentParser(
        description='Run AWSM with given config file.'
    )

    parser.add_argument(
        '-c', '--config_file',
        required=True,
        help='Path to .ini config file.'
    )
    parser.add_argument(
        '-sd', '--start_date',
        required=False,
        default=None,
        help='Overwrite the start date in the .ini and force a single day run. '
             'Format: YYYYMMDD or YYYY-MM-DD'
    )
    parser.add_argument(
        "-np", "--no_previous",
        action="store_true",
        help="Skip finding a previous snow state and storm day file. Usually "
             "used when running the first day."
    )
    parser.add_argument(
        '-t', '--threshold',
        action="store_true",
        help='Run iSnobal with different mass threshold'
    )
    parser.add_argument(
        '-mt', '--medium_threshold',
        type=int,
        default=25,
        help='Set the medium mass threshold. Default: 25'
    )

    return parser.parse_args(args)


def main():
    args = parse_arguments()

    # Run a single day only when given a start date via parameters
    if args.start_date is not None:
        # set dates and paths
        new_config = mod_config(
            args.config_file,
            args.start_date,
            args.no_previous,
            args.threshold,
            args.medium_threshold,
        )

        run_awsm(new_config)
    else:
        run_awsm_daily(args.config_file, args.no_previous)


if __name__ == '__main__':
    main()
