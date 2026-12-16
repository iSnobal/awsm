import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import pandas as pd
from inicheck.config import UserConfig
from inicheck.tools import cast_all_variables, get_user_config

from awsm.framework.config import (
    BACKUP_FILE,
    CORE_CONFIG_MODULES,
    apply_overrides,
    backup_config,
    read_config,
    run_folder,
    water_year_folder,
)
from awsm.tests.awsm_test_case import AWSMTestCase


class TestReadConfig(AWSMTestCase):
    """
    Test reading and checking the user config
    """

    def test_file_name(self):
        config = read_config(self.config_file)

        self.assertIsInstance(config, UserConfig)
        self.assertEqual(config.cfg["paths"]["basin"], "rme")

    def test_user_config(self):
        config = self.base_config

        self.assertIs(read_config(config), config)

    def test_errors_exit(self):
        config = self.base_config
        config.raw_cfg["awsm master"]["model_type"] = "unknown"
        config.apply_recipes()
        config = cast_all_variables(config, config.mcfg)

        with redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            read_config(config)


class TestApplyOverrides(AWSMTestCase):
    """
    Test setting values in the user config
    """

    def setUp(self):
        super().setUp()
        self.config = apply_overrides(
            self.base_config,
            {
                "grid": {"thresh_medium": "25"},
                "precip": {"storm_days_restart": None},
            },
        )

    def test_cast_value(self):
        self.assertEqual(self.config.cfg["grid"]["thresh_medium"], 25)

    def test_none_value(self):
        self.assertIsNone(self.config.cfg["precip"]["storm_days_restart"])

    def test_keeps_user_values(self):
        self.assertEqual(self.config.cfg["grid"]["thresh_normal"], 60)

    def test_keeps_recipe_defaults(self):
        self.assertEqual(
            self.config.cfg["awsm system"]["output_format"], "netcdf"
        )


class TestBackupConfig(AWSMTestCase):
    """
    Test writing the config backup
    """

    def test_backup_config(self):
        with tempfile.TemporaryDirectory() as folder:
            backup_config(self.base_config, folder)

            backup = get_user_config(
                os.path.join(folder, BACKUP_FILE), modules=CORE_CONFIG_MODULES
            )

        self.assertEqual(backup.cfg["paths"]["basin"], "rme")


class TestRunFolders(unittest.TestCase):
    """
    Test the water year and run folder names
    """

    def setUp(self):
        self.settings = {
            "time": {"time_zone": "utc"},
            "paths": {
                "path_dr": "/data/output",
                "basin": "test_basin",
                "project_name": "test_project",
                "folder_date_style": "start_end",
            },
        }
        self.wy_folder = os.path.join(
            "/data/output", "test_basin", "wy2023", "test_project"
        )

    def test_water_year_folder(self):
        self.assertEqual(
            water_year_folder(self.settings, pd.Timestamp("2023-04-15 00:00")),
            self.wy_folder,
        )

    def test_run_folder_start_end(self):
        self.assertEqual(
            run_folder(
                self.settings,
                pd.Timestamp("2023-04-15 00:00"),
                pd.Timestamp("2023-04-16 23:00"),
            ),
            os.path.join(self.wy_folder, "run20230415_20230416"),
        )

    def test_run_folder_day(self):
        self.settings["paths"]["folder_date_style"] = "day"

        self.assertEqual(
            run_folder(
                self.settings,
                pd.Timestamp("2023-04-15 00:00"),
                pd.Timestamp("2023-04-16 23:00"),
            ),
            os.path.join(self.wy_folder, "run20230415"),
        )


class TestReadConfigType(unittest.TestCase):
    """
    Test the error for a config of the wrong type
    """

    def test_wrong_type(self):
        with self.assertRaises(TypeError):
            read_config(1)
