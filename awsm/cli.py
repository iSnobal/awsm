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

DATE_TIME_FORMAT = "%Y-%m-%d %H:%M"
DAY_HOURS = pd.to_timedelta(23, unit="h")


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

    prev_day = start_date - pd.Timedelta(days=1)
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


def single_day_overrides(
    start_date: pd.Timestamp,
    end_date: pd.Timestamp | None = None,
) -> dict:
    """
    Get the start and end date for a single day run

    Parameters
    ----------
    start_date : pd.Timestamp
        Start of the day to run
    end_date : pd.Timestamp, optional
        End of the run when wanting to run less than one full day. Default: end of the day

    Returns
    -------
    dict
        Config values by section and item
    """
    day_end = start_date + DAY_HOURS
    if end_date is not None:
        day_end = min(day_end, end_date)

    return {
        "time": {
            "start_date": start_date.strftime(DATE_TIME_FORMAT),
            "end_date": day_end.strftime(DATE_TIME_FORMAT),
        }
    }


def threshold_rerun(
    config: UserConfig,
    start_date: pd.Timestamp,
    medium_threshold: int,
) -> dict:
    """
    Prepare a re-run of iSnobal for a day with a different medium mass
    threshold. The re-run overwrites the model output of that day.

    Parameters
    ----------
    config : UserConfig
        Parsed user config holding path information
    start_date : pd.Timestamp
        Day to re-run
    medium_threshold : int
        Medium mass threshold value

    Returns
    -------
    dict
        Config values by section and item
    """
    print(f"** Running model with medium mass threshold of: {medium_threshold}")

    output_format = config.cfg["awsm system"]["output_format"]
    if output_format != ZarrOutput.OUTPUT_FORMAT:
        current_day_output = run_folder(config.cfg, start_date, start_date + DAY_HOURS)
        for name in ("snow.nc", "em.nc"):
            output_file = os.path.join(current_day_output, name)
            if os.path.exists(output_file):
                os.remove(output_file)

    return {
        "grid": {"thresh_medium": medium_threshold},
        # No need to run SMRF again when changing the mass threshold for iSnobal
        "awsm master": {"run_smrf": False},
    }


def run_awsm_daily(config: UserConfig, no_previous: bool = False) -> None:
    """
    Run AWSM one day at a time over the date range of the config

    Parameters
    ----------
    config : UserConfig
        Parsed user config
    no_previous : bool
        Start the first day without the previous day output
    """
    end_date = config.cfg["time"]["end_date"]
    days = pd.date_range(config.cfg["time"]["start_date"], end_date, freq="D")

    for index, day in enumerate(days):
        new_config = copy.deepcopy(config)
        previous_day = None if no_previous and index == 0 else day
        overrides = single_day_overrides(day, end_date) | previous_day_overrides(
            new_config, previous_day
        )

        # Run awsm for the day
        run_awsm(apply_overrides(new_config, overrides))


def parse_arguments(args: list[str] | None = None) -> argparse.Namespace:
    """
    Parse the command line arguments

    Parameters
    ----------
    args : list of str, optional
        Command line arguments. Default: the arguments of the script call

    Returns
    -------
    argparse.Namespace
        Parsed arguments
    """
    args = sys.argv[1:] if args is None else args

    parser = argparse.ArgumentParser(description="Run AWSM with given config file.")

    parser.add_argument(
        "-c", "--config_file", required=True, help="Path to .ini config file."
    )
    parser.add_argument(
        "-sd",
        "--single_day",
        required=False,
        default=None,
        help="Overwrite the start date in the .ini and force a single day run. "
        "Format: YYYYMMDD or YYYY-MM-DD",
    )
    parser.add_argument(
        "-np",
        "--no_previous",
        action="store_true",
        help="Skip finding a previous snow state and storm day file. Usually "
        "used when running the first day.",
    )
    parser.add_argument(
        "-t",
        "--threshold",
        action="store_true",
        help="Run iSnobal with different mass threshold",
    )
    parser.add_argument(
        "-mt",
        "--medium_threshold",
        type=int,
        default=25,
        help="Set the medium mass threshold. Default: 25",
    )

    return parser.parse_args(args)


def main() -> None:
    args = parse_arguments()
    config = get_user_config(args.config_file, modules=CORE_CONFIG_MODULES)

    # Run a single day only when given a start date via parameters
    if args.single_day is not None:
        start_date = pd.Timestamp(args.single_day)
        overrides = single_day_overrides(start_date)

        if args.threshold:
            overrides |= threshold_rerun(config, start_date, args.medium_threshold)

        config = apply_overrides(config, overrides)

    run_awsm_daily(config, args.no_previous)


if __name__ == "__main__":
    main()
