import os
import unittest
from unittest import mock

import numpy as np
from inicheck.tools import cast_all_variables
from smrf.output.output_netcdf import OutputNetcdf

from awsm.framework.framework import AWSM
from awsm.tests.awsm_test_case import AWSMTestCase


class TestAWSM(AWSMTestCase):
    def test_compression_threads(self):
        config = self.base_config_copy()
        config.raw_cfg["awsm system"]["ithreads"] = 2
        config.apply_recipes()
        config = cast_all_variables(config, config.mcfg)

        with mock.patch.dict(os.environ):
            AWSM(config)

            self.assertEqual("2", os.environ[OutputNetcdf.BLOSC_THREADS_ENV])


class TestAWSMSetup(AWSMTestCase):
    """
    Test the setup steps of AWSM with the RME config
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.awsm = AWSM(cls.config_file)

    def test_output_folder(self):
        self.assertTrue(os.path.isdir(self.awsm.path_output))

    def test_project_description(self):
        with open(os.path.join(self.awsm.path_wy, "projectDescription.txt")) as f:
            self.assertEqual(f.read(), "fast rme test run")

    def test_model_settings(self):
        self.assertTrue(self.awsm.do_smrf)
        self.assertEqual(self.awsm.model_type, "ipysnobal")
        self.assertEqual(self.awsm.mass_thresh, [60, 10, 1])

    def test_output_variables_lower_case(self):
        self.assertIn("swi", self.awsm.pysnobal_output_vars)

    def test_topo_default_roughness(self):
        np.testing.assert_array_equal(
            self.awsm.topo.roughness, AWSM.DEFAULT_SURFACE_ROUGHNESS
        )

    def test_config_backup(self):
        self.assertTrue(
            os.path.isfile(
                os.path.join(self.awsm.path_output, "awsm_config_backup.ini")
            )
        )


class TestLogging(AWSMTestCase):
    """
    Test where AWSM sends its log
    """

    def test_log_file(self):
        a = AWSM(self.config_file)

        self.assertTrue(
            os.path.isfile(
                os.path.join(a.path_log, f"log_{a.folder_date_stamp}.out")
            )
        )

    def test_no_logs_folder(self):
        config = self.base_config_copy()
        config.raw_cfg["paths"]["folder_date_style"] = "day"
        config.raw_cfg["awsm system"]["log_to_file"] = False
        config.apply_recipes()
        config = cast_all_variables(config, config.mcfg)

        with mock.patch("awsm.framework.framework.logger.setup_logging") as setup:
            a = AWSM(config)

        self.assertIsNone(setup.call_args.args[0]["log_file"])
        self.assertFalse(os.path.exists(a.path_log))


class TestReadConfig(unittest.TestCase):
    """
    Test the error for a config of the wrong type
    """

    def test_wrong_type(self):
        with self.assertRaises(TypeError):
            AWSM.read_config(mock.MagicMock(), 1)


class TestParseUpdateWithLidar(unittest.TestCase):
    """
    Test reading the lidar update settings
    """

    def test_no_update(self):
        awsm = mock.MagicMock(config={})

        AWSM.parse_update_with_lidar(awsm)

        self.assertFalse(awsm.update_depth)

    def test_update(self):
        awsm = mock.MagicMock(
            config={
                "update depth": {
                    "update": True,
                    "update_file": "depth.nc",
                    "buffer": 400,
                    "flight_numbers": [1, 2],
                }
            }
        )

        AWSM.parse_update_with_lidar(awsm)

        self.assertTrue(awsm.update_depth)
        self.assertEqual(awsm.update_file, "depth.nc")
        self.assertEqual(awsm.update_buffer, 400)
        self.assertEqual(awsm.flight_numbers, [1, 2])
