import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytz
from zarr.errors import GroupNotFoundError

from awsm.interface.pysnobal_output import INITIAL_STATE_VARIABLES
from awsm.interface.pysnobal_zarr import ZarrOutput


class TestZarrOutput(unittest.TestCase):
    def setUp(self):
        self.projection_patch = patch(
            "awsm.interface.pysnobal_zarr.add_proj_from_file",
            return_value={
                "grid_mapping_name": "universal_transverse_mercator",
            },
        )
        self.projection_patch.start()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.init = {
            "x": np.array([1.0, 2.0], dtype="float32"),
            "y": np.array([3.0, 4.0], dtype="float32"),
        }
        self.myawsm = MagicMock()
        self.myawsm.pysnobal_output_vars = [
            *INITIAL_STATE_VARIABLES,
            "net_rad",
        ]
        self.myawsm.tzinfo = pytz.UTC
        self.myawsm.path_wy = Path(self.temp_dir.name)
        self.myawsm.zarr_store = "pysnobal.zarr"
        self.myawsm.end_date = pd.Timestamp("2023-01-01 23:00")
        self.start_date = pd.Timestamp("2023-01-01 00:00")

    def tearDown(self):
        self.projection_patch.stop()
        self.temp_dir.cleanup()

    def timestep_data(self, thickness=1.0):
        data = {
            name: np.full((2, 2), 1.0, dtype="float32")
            for name in INITIAL_STATE_VARIABLES
        }
        data["thickness"] = np.full((2, 2), thickness, dtype="float32")
        data["net_rad"] = np.full((2, 2), 125.0, dtype="float32")
        return data

    def run_output(self, timesteps, start=None, end=None):
        if start is not None:
            self.start_date = pd.Timestamp(start)
            self.myawsm.end_date = pd.Timestamp(end)

        output = ZarrOutput(
            self.init,
            self.start_date,
            self.myawsm,
        ).create()

        for timestep, data in timesteps:
            output.append(
                {
                    name: data[name]
                    for name in INITIAL_STATE_VARIABLES
                },
                {"net_rad": data["net_rad"]},
                timestep,
            )
        output.close()
        return output

    def test_writes_combined_selected_variables(self):
        expected = self.timestep_data()
        output = self.run_output(
            [(pd.Timestamp("2023-01-01 01:00"), expected)]
        )
        dataset = ZarrOutput.open_dataset(output.store)

        self.assertEqual(
            set(dataset.data_vars),
            {
                *self.myawsm.pysnobal_output_vars,
                "projection",
            },
        )
        self.assertEqual(dataset.sizes["time"], 1)
        self.assertEqual(
            dataset["projection"].attrs["grid_mapping_name"],
            "universal_transverse_mercator",
        )
        np.testing.assert_array_equal(
            dataset["thickness"][0],
            expected["thickness"],
        )
        np.testing.assert_array_equal(
            dataset["net_rad"][0],
            expected["net_rad"],
        )

        dataset.close()

    def test_output_visible_only_after_close(self):
        expected = self.timestep_data()
        output = ZarrOutput(
            self.init,
            self.start_date,
            self.myawsm,
        ).create()
        output.append(
            {name: expected[name] for name in INITIAL_STATE_VARIABLES},
            {"net_rad": expected["net_rad"]},
            pd.Timestamp("2023-01-01 01:00"),
        )

        with self.assertRaises(GroupNotFoundError):
            ZarrOutput.open_dataset(output.store)

        output.close()

        dataset = ZarrOutput.open_dataset(output.store)
        np.testing.assert_array_equal(
            dataset["thickness"][0],
            expected["thickness"],
        )
        dataset.close()

    def test_duplicate_timestep_in_run_keeps_last(self):
        timestep = pd.Timestamp("2023-01-01 01:00")
        initial = self.timestep_data(1.0)
        replacement = self.timestep_data(2.0)

        output = self.run_output(
            [
                (timestep, initial),
                (timestep, replacement),
            ]
        )

        dataset = ZarrOutput.open_dataset(output.store)
        self.assertEqual(dataset.sizes["time"], 1)
        np.testing.assert_array_equal(
            dataset["thickness"][0],
            replacement["thickness"],
        )
        np.testing.assert_array_equal(
            dataset["net_rad"][0],
            replacement["net_rad"],
        )
        dataset.close()

    def test_appends_new_day_and_preserves_existing_day(self):
        first_day = self.timestep_data(1.0)
        second_day = self.timestep_data(2.0)
        output = self.run_output([(self.start_date, first_day)])

        self.run_output(
            [(pd.Timestamp("2023-01-02"), second_day)],
            start="2023-01-02 00:00",
            end="2023-01-02 23:00",
        )

        dataset = ZarrOutput.open_dataset(output.store)
        np.testing.assert_array_equal(
            dataset.thickness[:, 0, 0],
            np.array([1.0, 2.0], dtype="float32"),
        )
        dataset.close()

    def test_rerun_replaces_existing_day(self):
        first_day = self.timestep_data(1.0)
        second_day = self.timestep_data(2.0)
        replacement = self.timestep_data(3.0)
        output = self.run_output([(self.start_date, first_day)])

        self.run_output(
            [(pd.Timestamp("2023-01-02"), second_day)],
            start="2023-01-02 00:00",
            end="2023-01-02 23:00",
        )
        self.run_output(
            [(pd.Timestamp("2023-01-02"), replacement)]
        )

        dataset = ZarrOutput.open_dataset(output.store)
        np.testing.assert_array_equal(
            dataset.thickness[:, 0, 0],
            np.array([1.0, 3.0], dtype="float32"),
        )
        dataset.close()

    def test_get_previous_state_selects_previous_hour(self):
        expected = self.timestep_data()
        output = self.run_output([(self.start_date, expected)])

        previous_state = ZarrOutput.get_previous_state(
            output.store,
            pd.Timestamp("2023-01-01 01:00"),
        )

        self.assertEqual(
            previous_state.time.values,
            np.datetime64("2023-01-01"),
        )
        np.testing.assert_array_equal(
            previous_state.thickness,
            expected["thickness"],
        )

    def test_get_previous_state_ignores_later_times(self):
        first_day = self.timestep_data(1.0)
        second_day = self.timestep_data(2.0)
        output = self.run_output(
            [(pd.Timestamp("2023-01-01 23:00"), first_day)]
        )
        self.run_output(
            [(pd.Timestamp("2023-01-02 00:00"), second_day)],
            start="2023-01-02 00:00",
            end="2023-01-02 23:00",
        )

        previous_state = ZarrOutput.get_previous_state(
            output.store,
            pd.Timestamp("2023-01-02"),
        )

        np.testing.assert_array_equal(
            previous_state.thickness,
            first_day["thickness"],
        )

    def test_get_previous_state_missing_time_raises(self):
        output = self.run_output(
            [(pd.Timestamp("2023-01-01 22:00"), self.timestep_data())]
        )

        with self.assertRaises(ValueError):
            ZarrOutput.get_previous_state(
                output.store,
                pd.Timestamp("2023-01-02"),
            )

