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
