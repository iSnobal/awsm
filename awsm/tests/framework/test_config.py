import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from inicheck.config import UserConfig
from inicheck.tools import cast_all_variables, get_user_config

from awsm.framework.config import (
    BACKUP_FILE,
    CORE_CONFIG_MODULES,
    backup_config,
    read_config,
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


class TestReadConfigType(unittest.TestCase):
    """
    Test the error for a config of the wrong type
    """

    def test_wrong_type(self):
        with self.assertRaises(TypeError):
            read_config(1)
