import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

import pandas as pd

from awsm.cli import (
    DAY_HOURS,
    main,
    parse_arguments,
    previous_day_overrides,
    run_awsm_daily,
    single_day_overrides,
    threshold_rerun,
)
from awsm.framework.config import CORE_CONFIG_MODULES

CONFIG_FILE = "/path/to/config.ini"
START_DATE = "2023-01-03"
DEFAULT_ARGUMENTS = {
    "config_file": CONFIG_FILE,
    "single_day": None,
    "no_previous": False,
    "threshold": False,
    "medium_threshold": 25,
}


class TestParseArguments(unittest.TestCase):
    """
    Test parsing the command line arguments
    """

    def test_config_file(self):
        self.assertEqual(
            vars(parse_arguments(["--config_file", CONFIG_FILE])),
            DEFAULT_ARGUMENTS,
        )

    def test_single_day(self):
        self.assertEqual(
            vars(
                parse_arguments(
                    ["--config_file", CONFIG_FILE, "--single_day", START_DATE]
                )
            ),
            {**DEFAULT_ARGUMENTS, "single_day": START_DATE},
        )

    def test_no_previous(self):
        self.assertEqual(
            vars(parse_arguments(["--config_file", CONFIG_FILE, "--no_previous"])),
            {**DEFAULT_ARGUMENTS, "no_previous": True},
        )

    def test_threshold(self):
        self.assertEqual(
            vars(parse_arguments(["--config_file", CONFIG_FILE, "--threshold"])),
            {**DEFAULT_ARGUMENTS, "threshold": True},
        )

    def test_threshold_and_value(self):
        self.assertEqual(
            vars(
                parse_arguments(
                    [
                        "--config_file", CONFIG_FILE,
                        "--threshold",
                        "--medium_threshold", "20",
                    ]
                )
            ),
            {**DEFAULT_ARGUMENTS, "threshold": True, "medium_threshold": 20},
        )


@patch("awsm.cli.run_awsm_daily")
@patch("awsm.cli.apply_overrides")
@patch("awsm.cli.get_user_config")
class TestMain(unittest.TestCase):
    """
    Test running the date range of the config or a single day
    """

    def main(self, *arguments: str) -> None:
        """
        Run main with the given command line arguments
        """
        with patch("sys.argv", ["awsm", "-c", CONFIG_FILE, *arguments]):
            main()

    def test_daily_runs(
        self, mock_get_user_config, mock_apply_overrides, mock_run_awsm_daily
    ):
        self.main()

        mock_get_user_config.assert_called_once_with(
            CONFIG_FILE, modules=CORE_CONFIG_MODULES
        )
        mock_apply_overrides.assert_not_called()
        mock_run_awsm_daily.assert_called_once_with(
            mock_get_user_config.return_value, False
        )

    def test_no_previous(
        self, mock_get_user_config, _mock_apply_overrides, mock_run_awsm_daily
    ):
        self.main("-np")

        mock_run_awsm_daily.assert_called_once_with(
            mock_get_user_config.return_value, True
        )

    def test_single_day(
        self, mock_get_user_config, mock_apply_overrides, mock_run_awsm_daily
    ):
        self.main("-sd", START_DATE)

        mock_apply_overrides.assert_called_once_with(
            mock_get_user_config.return_value,
            single_day_overrides(pd.Timestamp(START_DATE)),
        )
        mock_run_awsm_daily.assert_called_once_with(
            mock_apply_overrides.return_value, False
        )

    @patch("awsm.cli.threshold_rerun", return_value={"grid": {"thresh_medium": 20}})
    def test_single_day_threshold(
        self,
        mock_threshold_rerun,
        mock_get_user_config,
        mock_apply_overrides,
        _mock_run_awsm_daily,
    ):
        self.main("-sd", START_DATE, "-t", "-mt", "20")

        mock_threshold_rerun.assert_called_once_with(
            mock_get_user_config.return_value, pd.Timestamp(START_DATE), 20
        )
        mock_apply_overrides.assert_called_once_with(
            mock_get_user_config.return_value,
            {
                **single_day_overrides(pd.Timestamp(START_DATE)),
                **mock_threshold_rerun.return_value,
            },
        )

    @patch("awsm.cli.threshold_rerun")
    def test_threshold_without_start_date(
        self,
        mock_threshold_rerun,
        mock_get_user_config,
        mock_apply_overrides,
        mock_run_awsm_daily,
    ):
        self.main("-t")

        mock_threshold_rerun.assert_not_called()
        mock_apply_overrides.assert_not_called()
        mock_run_awsm_daily.assert_called_once_with(
            mock_get_user_config.return_value, False
        )


class TestThresholdRerun(unittest.TestCase):
    """
    Test preparing the re-run of a day with a different mass threshold
    """

    def setUp(self):
        self.config = MagicMock(cfg={"awsm system": {"output_format": "netcdf"}})
        self.start = pd.Timestamp(f"{START_DATE} 00:00")
        self.end = pd.Timestamp(f"{START_DATE} 23:00")

    def threshold_rerun(self) -> tuple[dict, str]:
        """
        Run threshold_rerun and return the overrides with the printed output
        """
        with redirect_stdout(StringIO()) as stdout:
            overrides = threshold_rerun(self.config, self.start, 25)

        return overrides, stdout.getvalue()

    def test_overrides(self):
        with patch("awsm.cli.run_folder", return_value="/path/to/run"):
            overrides, stdout = self.threshold_rerun()

        self.assertEqual(
            overrides,
            {
                "grid": {"thresh_medium": 25},
                "awsm master": {"run_smrf": False},
            },
        )
        self.assertIn("Running model with medium mass threshold of: 25", stdout)

    def test_removes_netcdf_output(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("snow.nc", "em.nc"):
                open(os.path.join(folder, name), "w").close()

            with patch("awsm.cli.run_folder", return_value=folder) as mock_run_folder:
                self.threshold_rerun()

            mock_run_folder.assert_called_once_with(
                self.config.cfg, self.start, self.end
            )
            self.assertEqual(os.listdir(folder), [])

    @patch("awsm.cli.os.remove")
    @patch("awsm.cli.run_folder")
    def test_keeps_zarr_output(self, mock_run_folder, mock_remove):
        self.config.cfg["awsm system"]["output_format"] = "zarr"

        self.threshold_rerun()

        mock_run_folder.assert_not_called()
        mock_remove.assert_not_called()


@patch("awsm.cli.run_awsm")
@patch("awsm.cli.apply_overrides")
@patch("awsm.cli.previous_day_overrides", return_value={})
class TestRunAwsmDaily(unittest.TestCase):
    """
    Test the daily runs over the date range of the config
    """

    def setUp(self):
        self.days = list(pd.date_range("2023-01-01", periods=4, freq="D"))
        self.end_date = self.days[-1] + DAY_HOURS
        self.config = MagicMock(
            cfg={
                "time": {
                    "start_date": self.days[0],
                    "end_date": self.end_date,
                },
            }
        )

    def test_days(
        self, mock_previous_overrides, mock_apply_overrides, mock_run_awsm
    ):
        run_awsm_daily(self.config)

        self.assertEqual(mock_run_awsm.call_count, len(self.days))
        self.assertEqual(
            [call.args[1] for call in mock_previous_overrides.call_args_list],
            self.days,
        )
        self.assertEqual(
            [call.args[1] for call in mock_apply_overrides.call_args_list],
            [single_day_overrides(day, self.end_date) for day in self.days],
        )

    def test_partial_last_day(
        self, _mock_previous_overrides, mock_apply_overrides, _mock_run_awsm
    ):
        end_date = self.days[-1] + pd.Timedelta(hours=12)
        self.config.cfg["time"]["end_date"] = end_date

        run_awsm_daily(self.config)

        self.assertEqual(
            mock_apply_overrides.call_args_list[-1].args[1],
            single_day_overrides(self.days[-1], end_date),
        )

    def test_no_previous(
        self, mock_previous_overrides, _mock_apply_overrides, mock_run_awsm
    ):
        run_awsm_daily(self.config, True)

        self.assertEqual(mock_run_awsm.call_count, len(self.days))
        # Only the first day starts without the previous day
        self.assertEqual(
            [call.args[1] for call in mock_previous_overrides.call_args_list],
            [None, *self.days[1:]],
        )


class TestSingleDayOverrides(unittest.TestCase):
    """
    Test the dates of a single day run
    """

    def test_single_day(self):
        self.assertEqual(
            single_day_overrides(pd.Timestamp("2022-12-01 05:00")),
            {
                "time": {
                    "start_date": "2022-12-01 05:00",
                    "end_date": "2022-12-02 04:00",
                }
            },
        )

    def test_end_date_within_day(self):
        self.assertEqual(
            single_day_overrides(
                pd.Timestamp("2022-12-01 05:00"), pd.Timestamp("2022-12-01 12:00")
            ),
            {
                "time": {
                    "start_date": "2022-12-01 05:00",
                    "end_date": "2022-12-01 12:00",
                }
            },
        )


class TestPreviousDayOverrides(unittest.TestCase):
    """
    Test continuing from the previous day output
    """

    def setUp(self):
        self.config = MagicMock(
            cfg={
                "awsm system": {
                    "output_format": "netcdf",
                    "zarr_store": "custom.zarr",
                },
            }
        )
        self.start_date = pd.Timestamp("2023-04-16 00:00")
        self.prev_day = pd.Timestamp("2023-04-15 00:00")
        self.prev_output = "/path/to/previous_output"

    @patch("awsm.cli.run_folder")
    def test_netcdf(self, mock_run_folder):
        mock_run_folder.return_value = self.prev_output

        overrides = previous_day_overrides(self.config, self.start_date)

        mock_run_folder.assert_called_once_with(
            self.config.cfg, self.prev_day, self.prev_day + DAY_HOURS
        )
        self.assertEqual(
            overrides,
            {
                "files": {
                    "init_type": "netcdf_out",
                    "init_file": os.path.join(self.prev_output, "snow.nc"),
                },
                "precip": {
                    "storm_days_restart": os.path.join(
                        self.prev_output, "storm_days.nc"
                    ),
                },
            },
        )

    @patch("awsm.cli.water_year_folder", return_value="/path/to")
    @patch("awsm.cli.run_folder")
    def test_zarr_store(self, mock_run_folder, mock_water_year_folder):
        self.config.cfg["awsm system"]["output_format"] = "zarr"
        mock_run_folder.return_value = self.prev_output

        overrides = previous_day_overrides(self.config, self.start_date)

        mock_water_year_folder.assert_called_once_with(
            self.config.cfg, self.prev_day
        )
        self.assertEqual(
            overrides["files"],
            {
                "init_type": "zarr_out",
                "init_file": os.path.join("/path/to", "custom.zarr"),
            },
        )

    def test_no_previous(self):
        self.assertEqual(
            previous_day_overrides(self.config, None),
            {
                "files": {"init_type": None, "init_file": None},
                "precip": {"storm_days_restart": None},
            },
        )
