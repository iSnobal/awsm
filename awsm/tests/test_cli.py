import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

import pandas as pd

from awsm.cli import (
    DAY_HOURS,
    main,
    mod_config,
    parse_arguments,
    previous_day_overrides,
    run_awsm_daily,
    single_day_overrides,
)

CONFIG_FILE = "/path/to/config.ini"
START_DATE = "2023-01-03"
DEFAULT_ARGUMENTS = {
    "config_file": CONFIG_FILE,
    "start_date": None,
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

    def test_start_date(self):
        self.assertEqual(
            vars(
                parse_arguments(
                    ["--config_file", CONFIG_FILE, "--start_date", START_DATE]
                )
            ),
            {**DEFAULT_ARGUMENTS, "start_date": START_DATE},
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
@patch("awsm.cli.run_awsm")
@patch("awsm.cli.mod_config")
class TestMain(unittest.TestCase):
    """
    Test choosing between a single day and a daily run
    """

    def test_daily_runs(self, mock_mod_config, mock_run_awsm, mock_run_awsm_daily):
        with patch("sys.argv", ["awsm", "-c", CONFIG_FILE]):
            main()

        mock_run_awsm_daily.assert_called_once_with(CONFIG_FILE, False)
        mock_mod_config.assert_not_called()
        mock_run_awsm.assert_not_called()

    def test_single_day(self, mock_mod_config, mock_run_awsm, mock_run_awsm_daily):
        with patch("sys.argv", ["awsm", "-c", CONFIG_FILE, "-sd", START_DATE]):
            main()

        mock_mod_config.assert_called_once_with(
            CONFIG_FILE, START_DATE, False, False, 25
        )
        mock_run_awsm.assert_called_once_with(mock_mod_config.return_value)
        mock_run_awsm_daily.assert_not_called()


@patch("awsm.cli.apply_overrides")
@patch("awsm.cli.previous_day_overrides")
@patch("awsm.cli.parse_config")
class TestModConfig(unittest.TestCase):
    """
    Test the config for a single day run
    """

    def setUp(self):
        self.config = MagicMock(cfg={"awsm system": {"output_format": "netcdf"}})
        self.start = pd.Timestamp(f"{START_DATE} 00:00")
        self.end = pd.Timestamp(f"{START_DATE} 23:00")
        self.time_overrides = single_day_overrides(self.start)
        self.previous_overrides = {"files": {"init_file": "snow.nc"}}

    def mod_config(
        self,
        mock_parse_config: MagicMock,
        mock_previous_overrides: MagicMock,
        no_previous: bool = False,
        threshold: bool = False,
    ) -> tuple[MagicMock, str]:
        """
        Run mod_config with the mocked config and previous day overrides
        and return the config with the printed output
        """
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = self.previous_overrides

        with redirect_stdout(StringIO()) as stdout:
            config = mod_config(
                CONFIG_FILE,
                START_DATE,
                no_previous=no_previous,
                threshold=threshold,
                medium_threshold=25,
            )

        return config, stdout.getvalue()

    def test_previous(
        self, mock_parse_config, mock_previous_overrides, mock_apply_overrides
    ):
        config, _ = self.mod_config(mock_parse_config, mock_previous_overrides)

        mock_parse_config.assert_called_once_with(CONFIG_FILE)
        mock_previous_overrides.assert_called_once_with(self.config, self.start)
        mock_apply_overrides.assert_called_once_with(
            self.config, {**self.time_overrides, **self.previous_overrides}
        )
        self.assertIs(config, mock_apply_overrides.return_value)

    def test_no_previous(
        self, mock_parse_config, mock_previous_overrides, mock_apply_overrides
    ):
        self.mod_config(mock_parse_config, mock_previous_overrides, no_previous=True)

        mock_previous_overrides.assert_called_once_with(self.config, None)
        mock_apply_overrides.assert_called_once_with(
            self.config, {**self.time_overrides, **self.previous_overrides}
        )

    @patch("awsm.cli.run_folder")
    def test_threshold(
        self,
        mock_run_folder,
        mock_parse_config,
        mock_previous_overrides,
        mock_apply_overrides,
    ):
        _, stdout = self.mod_config(
            mock_parse_config, mock_previous_overrides, threshold=True
        )

        mock_run_folder.assert_called_once_with(
            self.config.cfg, self.start, self.end
        )
        mock_apply_overrides.assert_called_once_with(
            self.config,
            {
                **self.time_overrides,
                **self.previous_overrides,
                "grid": {"thresh_medium": 25},
                "awsm master": {"run_smrf": False},
            },
        )
        self.assertIn("Running model with medium mass threshold of: 25", stdout)

    @patch("awsm.cli.os.remove")
    @patch("awsm.cli.run_folder")
    def test_threshold_keeps_zarr_output(
        self,
        mock_run_folder,
        mock_remove,
        mock_parse_config,
        mock_previous_overrides,
        _mock_apply_overrides,
    ):
        self.config.cfg["awsm system"]["output_format"] = "zarr"

        self.mod_config(mock_parse_config, mock_previous_overrides, threshold=True)

        mock_run_folder.assert_not_called()
        mock_remove.assert_not_called()


@patch("awsm.cli.run_awsm")
@patch("awsm.cli.apply_overrides")
@patch("awsm.cli.previous_day_overrides", return_value={})
@patch("awsm.cli.parse_config")
class TestRunAwsmDaily(unittest.TestCase):
    """
    Test the daily runs over the date range of the config
    """

    def setUp(self):
        self.days = list(pd.date_range("2023-01-01", periods=4, freq="D"))
        self.config = MagicMock(
            cfg={
                "time": {
                    "start_date": self.days[0],
                    "end_date": self.days[-1] + DAY_HOURS,
                },
            }
        )

    def test_days(
        self,
        mock_parse_config,
        mock_previous_overrides,
        mock_apply_overrides,
        mock_run_awsm,
    ):
        mock_parse_config.return_value = self.config

        run_awsm_daily(CONFIG_FILE)

        self.assertEqual(mock_run_awsm.call_count, len(self.days))
        self.assertEqual(
            [call.args[1] for call in mock_previous_overrides.call_args_list],
            self.days,
        )
        self.assertEqual(
            [call.args[1] for call in mock_apply_overrides.call_args_list],
            [single_day_overrides(day) for day in self.days],
        )

    def test_no_previous(
        self,
        mock_parse_config,
        mock_previous_overrides,
        _mock_apply_overrides,
        mock_run_awsm,
    ):
        mock_parse_config.return_value = self.config

        run_awsm_daily(CONFIG_FILE, True)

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
