import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import xarray as xr

from awsm.data.init_model import FREEZE, ModelInit


class TestModelInit(unittest.TestCase):
    def setUp(self):
        self.mask = np.array([[1, 0], [1, 1]], dtype="uint8")
        self.topo = MagicMock(
            x=np.array([1.0, 2.0]),
            y=np.array([3.0, 4.0]),
            mask=self.mask,
            roughness=np.ones((2, 2)),
            dem=np.full((2, 2), 1000.0),
        )
        self.config = {
            "files": {
                "init_file": None,
                "init_type": None,
            },
            "awsm master": {
                "model_type": "ipysnobal",
            },
        }

    def create_model_init(self):
        return ModelInit(
            self.config,
            self.topo,
            "/output",
            pd.Timestamp("2023-01-02"),
        )

    def output_dataset(self, time=None):
        return xr.Dataset(
            {
                "thickness": (("y", "x"), np.full((2, 2), 1.5)),
                "snow_density": (("y", "x"), np.full((2, 2), 300.0)),
                "temp_surf": (("y", "x"), np.full((2, 2), -4.0)),
                "temp_lower": (("y", "x"), np.full((2, 2), -3.0)),
                "temp_snowcover": (("y", "x"), np.full((2, 2), -2.0)),
                "water_saturation": (("y", "x"), np.full((2, 2), 5.0)),
            },
            coords={"time": time} if time is not None else None,
        )

    def test_zero_init_uses_shared_output_mapping(self):
        model_init = self.create_model_init()

        zero = np.full((2, 2), 0.0)
        cold = np.full((2, 2), -75.0 + FREEZE)

        np.testing.assert_array_equal(model_init.init["z_s"], zero)
        np.testing.assert_array_equal(model_init.init["rho"], zero)
        np.testing.assert_array_equal(model_init.init["h2o_sat"], zero)
        np.testing.assert_array_equal(model_init.init["T_s_0"], cold)
        np.testing.assert_array_equal(model_init.init["T_s_l"], cold)
        np.testing.assert_array_equal(model_init.init["T_s"], cold)

    def test_set_output_init_maps_dataset_values(self):
        model_init = self.create_model_init()
        output = self.output_dataset()

        model_init.set_output_init(output)

        np.testing.assert_array_equal(
            model_init.init["z_s"],
            output.thickness.values,
        )
        np.testing.assert_array_equal(
            model_init.init["h2o_sat"],
            output.water_saturation.values,
        )

    @patch("awsm.data.init_model.ZarrOutput.get_previous_state")
    def test_zarr_init_dispatches_and_logs_selected_time(self, get_previous_state):
        previous_time = pd.Timestamp("2023-01-01 23:00")
        previous_state = self.output_dataset(previous_time)
        get_previous_state.return_value = previous_state
        self.config["files"] = {
            "init_file": "/output/pysnobal.zarr",
            "init_type": "zarr_out",
        }

        with self.assertLogs("awsm.data.init_model", level="INFO") as logs:
            model_init = self.create_model_init()

        get_previous_state.assert_called_once_with(
            "/output/pysnobal.zarr",
            pd.Timestamp("2023-01-02"),
        )
        self.assertTrue(
            any(
                str(previous_state.time.values) in message
                for message in logs.output
            )
        )
        np.testing.assert_array_equal(
            model_init.init["z_s"],
            np.full((2, 2), 1.5),
        )
