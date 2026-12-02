from inicheck.config import MasterConfig

from awsm.framework.framework import AWSM
from awsm.tests.awsm_test_case import AWSMTestCase


class TestCreateSMRFConfig(AWSMTestCase):
    """
    Test the SMRF config created from the AWSM config
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.awsm = AWSM(cls.config_file)

    def test_smrf_sections(self):
        smrf_sections = MasterConfig(modules="smrf").cfg.keys()

        self.assertEqual(
            list(self.awsm.smrf_connector.smrf_config.cfg),
            [
                section
                for section in self.awsm.settings
                if section in smrf_sections
            ],
        )

    def test_no_awsm_sections(self):
        awsm_sections = MasterConfig(modules="awsm").cfg.keys()

        for section in self.awsm.smrf_connector.smrf_config.cfg:
            self.assertNotIn(section, awsm_sections)
