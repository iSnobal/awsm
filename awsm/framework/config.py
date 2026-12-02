import os
import sys
from datetime import datetime

import pytz
from inicheck.config import UserConfig
from inicheck.output import generate_config, print_config_report
from inicheck.tools import cast_all_variables, check_config, get_user_config
from smrf.utils import utils

# Model components with a CoreConfig.ini for the user config
CORE_CONFIG_MODULES = ["smrf", "awsm"]
BACKUP_FILE = "awsm_config_backup.ini"
RUN_DATE_FORMAT = "%Y%m%d"


def read_config(config: str | UserConfig) -> UserConfig:
    """
    Read and check the user config (.ini)

    Parameters
    ----------
    config : str or UserConfig
        Path to the config file or a parsed user config

    Returns
    -------
    UserConfig
        Checked user config

    Raises
    ------
    TypeError
        If the config is neither a file name nor a UserConfig instance
    """
    if isinstance(config, str):
        config = get_user_config(config, modules=CORE_CONFIG_MODULES)

    elif not isinstance(config, UserConfig):
        raise TypeError(
            "Config passed to AWSM is neither file name nor UserConfig instance"
        )

    warnings, errors = check_config(config)
    if len(errors) > 0:
        print_config_report(warnings, errors)
        print("Errors in the config file. See configuration status report above.")
        sys.exit()

    return config


def apply_overrides(config: UserConfig, overrides: dict) -> UserConfig:
    """
    Set values in the user config and apply the recipes and types again

    Parameters
    ----------
    config : UserConfig
        User config to change
    overrides : dict
        Values by section and item

    Returns
    -------
    UserConfig
        User config with the overrides applied
    """
    for section, items in overrides.items():
        config.raw_cfg[section].update(items)

    config.apply_recipes()
    return cast_all_variables(config, config.mcfg)


def backup_config(config: UserConfig, folder: str) -> None:
    """
    Write the full user config to a folder

    Parameters
    ----------
    config : UserConfig
        User config with recipes applied
    folder : str
        Folder for the config backup
    """
    generate_config(config, os.path.join(folder, BACKUP_FILE))


def water_year_folder(settings: dict, date: datetime) -> str:
    """
    Get the project folder for the water year of a date

    Parameters
    ----------
    settings : dict
        Cast values of the user config by section and item
    date : datetime
        Date within the water year

    Returns
    -------
    str
        Absolute path to the project folder of the water year
    """
    time_zone = pytz.timezone(settings["time"]["time_zone"])
    water_year = utils.water_day(date.replace(tzinfo=time_zone))[1]

    return os.path.join(
        os.path.abspath(settings["paths"]["path_dr"]),
        settings["paths"]["basin"],
        f"wy{water_year}",
        settings["paths"]["project_name"],
    )


def run_folder(settings: dict, start_date: datetime, end_date: datetime) -> str:
    """
    Get the output folder of a run, named with the start date, or start and
    end date, depending on the folder date style

    Parameters
    ----------
    settings : dict
        Cast values of the user config by section and item
    start_date : datetime
        Start of the run
    end_date : datetime
        End of the run

    Returns
    -------
    str
        Absolute path to the run output folder
    """
    date_stamp = start_date.strftime(RUN_DATE_FORMAT)
    if settings["paths"]["folder_date_style"] != "day":
        date_stamp += f"_{end_date.strftime(RUN_DATE_FORMAT)}"

    return os.path.join(water_year_folder(settings, start_date), f"run{date_stamp}")
