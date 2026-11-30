import os
from unittest import mock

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
