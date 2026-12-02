import os
import sys

from inicheck.config import UserConfig
from inicheck.output import generate_config, print_config_report
from inicheck.tools import check_config, get_user_config

# Model components with a CoreConfig.ini for the user config
CORE_CONFIG_MODULES = ["smrf", "awsm"]
BACKUP_FILE = "awsm_config_backup.ini"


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
