import argparse
import copy
import os
import sys
from pathlib import Path

import pandas as pd
import pytz
from inicheck.tools import UserConfig, cast_all_variables, get_user_config

from awsm.framework.framework import run_awsm
from awsm.interface.pysnobal_output import (
    NETCDF_OUT_INIT_TYPE,
)
from awsm.interface.pysnobal_zarr import ZarrOutput
from smrf.utils import utils

DATE_FORMAT = '%Y%m%d'
DATE_TIME_FORMAT = '%Y-%m-%d %H:%M'
DAY_HOURS = pd.to_timedelta(23, unit='h')


def output_for_date(config: UserConfig, date: pd.Timestamp):
    """
    Get absolute folder path for model output of a date

    Parameters
    ----------
    config: UserConfig
        Parsed user config holding path information
    date : datetime
        Date to generate path for

    Returns
    -------
    str
        Absolute path to output folder
    """
    # Get the water year
    tzinfo = pytz.timezone(config.cfg['time']['time_zone'])
    wy = utils.water_day(date.replace(tzinfo=tzinfo))[1]

    # Get base output location
    paths = config.cfg['paths']
    return os.path.join(
        paths['path_dr'],
        paths['basin'],
        'wy{}'.format(wy),
        paths['project_name'],
        f'run{format(date.strftime(DATE_FORMAT))}',
    )


def set_previous_day_outputs(
    config: UserConfig,
    start_date: pd.Timestamp | None,
) -> UserConfig:
    """
    Set the snow state and storm days from the previous day output in the
    config to continue the model run. If "None" is given for the output date,
    then the variables will be set to that.

    Parameters
    ----------
    config : UserConfig
        Parsed user config holding path information
    start_date : datetime, None
        Date to generate path for or "None"

    Returns
    -------
    UserConfig
        Updated user config with previous day output paths set
    """
    if start_date is not None:
        prev_day = start_date - pd.to_timedelta(1, unit="D")
        previous_output = output_for_date(config, prev_day)

        # Snow state variables
        awsm_system = config.cfg["awsm system"]
        if awsm_system["output_format"] == ZarrOutput.OUTPUT_FORMAT:
            config.raw_cfg["files"]["init_type"] = ZarrOutput.INIT_TYPE
            config.raw_cfg["files"]["init_file"] = os.path.join(
                Path(previous_output).parent,
                awsm_system["zarr_store"],
            )
        else:
            config.raw_cfg["files"]["init_type"] = NETCDF_OUT_INIT_TYPE
            config.raw_cfg["files"]["init_file"] = os.path.join(
                previous_output, "snow.nc"
            )
        # Snowfall days
        config.raw_cfg["precip"]["storm_days_restart"] = os.path.join(
            previous_output, "storm_days.nc"
        )
    else:
        config.raw_cfg["files"]["init_type"] = None
        config.raw_cfg["files"]["init_file"] = None
        config.raw_cfg["precip"]["storm_days_restart"] = None

    return config


def apply_and_cast_variables(config: UserConfig) -> UserConfig:
    """
    Apply recipes and cast all variables in the config

    Parameters
    ----------
    config : UserConfig
        Parsed user config to apply recipes and cast variables

    Returns
    -------
    UserConfig
        Updated user config with applied recipes and cast variables
    """
    config.apply_recipes()
    return cast_all_variables(config, config.mcfg)


def parse_config(config_file) -> UserConfig:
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
    config = get_user_config(config_file, modules=['smrf', 'awsm'])

    return apply_and_cast_variables(config)


def set_single_day(config: UserConfig, start_date: str) \
    -> Tuple[UserConfig, pd.Timestamp]:
    """
    Set the start and end date for a single day run

    Parameters
    ----------
    config : UserConfig
        Parsed user config holding path information
    start_date : str
        Day to run

    Returns
    -------
    Tuple of UserConfig and start_date
    """
    start_date = pd.Timestamp(start_date)
    end_date = start_date + DAY_HOURS

    config.raw_cfg['time']['start_date'] = start_date.strftime(DATE_TIME_FORMAT)
    config.raw_cfg['time']['end_date'] = end_date.strftime(DATE_TIME_FORMAT)

    return config, start_date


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
    config, start_date = set_single_day(config, start_date)

    if no_previous:
        # Run without initialization from previous day
        config = set_previous_day_outputs(config, None)
    else:
        config = set_previous_day_outputs(config, start_date)

    if threshold:
        config.raw_cfg['grid']['thresh_medium'] = medium_threshold
        print(
            f"** Running model with medium mass threshold of: {medium_threshold}"
        )
        # No need to run SMRF again when changing the mass threshold for iSnobal
        config.raw_cfg['awsm master']['run_smrf'] = False

        output_format = config.cfg["awsm system"]["output_format"]
        if output_format != ZarrOutput.OUTPUT_FORMAT:
            current_day_output = output_for_date(config, start_date)
            snow_nc = os.path.join(current_day_output, 'snow.nc')
            if os.path.exists(snow_nc):
                os.remove(snow_nc)

            em_nc = os.path.join(current_day_output, 'em.nc')
            if os.path.exists(em_nc):
                os.remove(em_nc)

    return apply_and_cast_variables(config)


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
        new_config, start_day = set_single_day(new_config, start_day)

        if first_day and no_previous:
            new_config = set_previous_day_outputs(new_config, None)
        else:
            new_config = set_previous_day_outputs(new_config, start_day)

        new_config = apply_and_cast_variables(new_config)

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
