import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from unittest.mock import MagicMock, patch

import pandas as pd

from awsm.cli import (
    DATE_TIME_FORMAT,
    DAY_HOURS,
    main,
    mod_config,
    parse_arguments,
    previous_day_overrides,
    run_awsm_daily,
    single_day_overrides,
)


class TestPreviousDayOverrides(unittest.TestCase):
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

    @patch("awsm.cli.run_folder")
    def test_netcdf(self, mock_run_folder):
        prev_output_path = "/path/to/previous_output"
        mock_run_folder.return_value = prev_output_path

        overrides = previous_day_overrides(self.config, self.start_date)

        mock_run_folder.assert_called_once_with(
            self.config.cfg, self.prev_day, self.prev_day + DAY_HOURS
        )
        self.assertEqual(
            overrides,
            {
                "files": {
                    "init_type": "netcdf_out",
                    "init_file": os.path.join(prev_output_path, "snow.nc"),
                },
                "precip": {
                    "storm_days_restart": os.path.join(
                        prev_output_path, "storm_days.nc"
                    ),
                },
            },
        )

    @patch("awsm.cli.water_year_folder")
    @patch("awsm.cli.run_folder")
    def test_zarr_store(self, mock_run_folder, mock_water_year_folder):
        self.config.cfg["awsm system"]["output_format"] = "zarr"
        mock_run_folder.return_value = "/path/to/previous_output"
        mock_water_year_folder.return_value = "/path/to"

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


class TestSingleDayOverrides(unittest.TestCase):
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


class TestModConfig(unittest.TestCase):
    def setUp(self):
        self.config = MagicMock(
            cfg={"awsm system": {"output_format": "netcdf"}},
        )
        self.start_date = "2023-01-03"
        self.start = pd.Timestamp(f"{self.start_date} 00:00")
        self.end = pd.Timestamp(f"{self.start_date} 23:00")
        self.time_overrides = {
            "time": {
                "start_date": self.start.strftime(DATE_TIME_FORMAT),
                "end_date": self.end.strftime(DATE_TIME_FORMAT),
            }
        }
        self.previous_overrides = {"files": {"init_file": "snow.nc"}}

    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.parse_config")
    def test_mod_config_no_previous_no_threshold(
        self, mock_parse_config, mock_apply_overrides
    ):
        mock_parse_config.return_value = self.config
        config_file = "/path/to/config.ini"

        config = mod_config(
            config_file,
            self.start_date,
            no_previous=True,
            threshold=False,
            medium_threshold=25,
        )

        mock_parse_config.assert_called_with(config_file)
        mock_apply_overrides.assert_called_once_with(
            self.config,
            {
                **self.time_overrides,
                "files": {"init_type": None, "init_file": None},
                "precip": {"storm_days_restart": None},
            },
        )
        self.assertIs(config, mock_apply_overrides.return_value)

    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.previous_day_overrides")
    @patch("awsm.cli.parse_config")
    def test_mod_config_with_previous_no_threshold(
        self, mock_parse_config, mock_previous_overrides, mock_apply_overrides
    ):
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = self.previous_overrides

        mod_config(
            "/path/to/config.ini",
            self.start_date,
            no_previous=False,
            threshold=False,
            medium_threshold=25,
        )

        mock_previous_overrides.assert_called_once_with(self.config, self.start)
        mock_apply_overrides.assert_called_once_with(
            self.config, {**self.time_overrides, **self.previous_overrides}
        )

    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.run_folder")
    @patch("awsm.cli.previous_day_overrides")
    @patch("awsm.cli.parse_config")
    def test_mod_config_with_previous_and_threshold(
        self,
        mock_parse_config,
        mock_previous_overrides,
        mock_run_folder,
        mock_apply_overrides,
    ):
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = self.previous_overrides
        mock_run_folder.return_value = "/path/to/previous"

        stdout = StringIO()

        with redirect_stdout(stdout):
            mod_config(
                "/path/to/config.ini",
                self.start_date,
                no_previous=False,
                threshold=True,
                medium_threshold=25,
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
        self.assertIn(
            "Running model with medium mass threshold of: 25", stdout.getvalue()
        )

    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.os.remove")
    @patch("awsm.cli.run_folder")
    @patch("awsm.cli.previous_day_overrides")
    @patch("awsm.cli.parse_config")
    def test_mod_config_threshold_keeps_zarr_output(
        self,
        mock_parse_config,
        mock_previous_overrides,
        mock_run_folder,
        mock_remove,
        _mock_apply_overrides,
    ):
        self.config.cfg["awsm system"]["output_format"] = "zarr"
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = self.previous_overrides

        with redirect_stdout(StringIO()):
            mod_config(
                "/path/to/config.ini",
                self.start_date,
                no_previous=False,
                threshold=True,
                medium_threshold=25,
            )

        mock_run_folder.assert_not_called()
        mock_remove.assert_not_called()


class TestRunAwsmDaily(unittest.TestCase):
    def setUp(self):
        config = {
            "time": {
                "start_date": datetime.strptime("2023-01-01 00:00", DATE_TIME_FORMAT),
                "end_date": datetime.strptime("2023-01-04 23:00", DATE_TIME_FORMAT),
            },
        }
        self.config = MagicMock(cfg=config)

    @patch("awsm.cli.run_awsm")
    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.previous_day_overrides")
    @patch("awsm.cli.parse_config")
    def test_run_multiple_days(
        self,
        mock_parse_config,
        mock_previous_overrides,
        mock_apply_overrides,
        mock_run_awsm,
    ):
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = {}

        run_awsm_daily("/path/to/config.ini")

        assert mock_run_awsm.call_count == 4
        for index, arguments in enumerate(mock_previous_overrides.call_args_list):
            day = self.config.cfg["time"]["start_date"] + pd.Timedelta(days=index)
            self.assertEqual(arguments[0][1], day)
            self.assertEqual(
                mock_apply_overrides.call_args_list[index][0][1],
                single_day_overrides(pd.Timestamp(day)),
            )

    @patch("awsm.cli.run_awsm")
    @patch("awsm.cli.apply_overrides")
    @patch("awsm.cli.previous_day_overrides")
    @patch("awsm.cli.parse_config")
    def test_run_multiple_days_no_previous(
        self,
        mock_parse_config,
        mock_previous_overrides,
        _mock_apply_overrides,
        mock_run_awsm,
    ):
        mock_parse_config.return_value = self.config
        mock_previous_overrides.return_value = {}

        run_awsm_daily("/path/to/config.ini", True)

        # Four days as configured in the setUp
        assert mock_run_awsm.call_count == 4

        # Check that each daily run has the previous day set with the proper date
        for index, arguments in enumerate(mock_previous_overrides.call_args_list):
            date = arguments[0][1]
            if index == 0:
                # First day will not set previous day inputs
                self.assertIsNone(date)
            else:
                self.assertEqual(
                    date,
                    self.config.cfg["time"]["start_date"]
                    + pd.Timedelta(days=index),
                )


class TestParseArguments(unittest.TestCase):
    def test_parse_minimum_required(self):
        parsed_args = parse_arguments(
            ['--config_file', 'config.ini']
        )
        assert parsed_args.config_file == 'config.ini'
        assert parsed_args.start_date is None
        assert parsed_args.no_previous is False
        assert parsed_args.threshold is False
        assert parsed_args.medium_threshold == 25

    def test_parse_with_start_date(self):
        parsed_args = parse_arguments(
            ['--config_file', 'config.ini', '--start_date', '2023-01-01']
        )
        assert parsed_args.config_file == 'config.ini'
        assert parsed_args.start_date == '2023-01-01'
        assert parsed_args.no_previous is False
        assert parsed_args.threshold is False
        assert parsed_args.medium_threshold == 25

    def test_parse_no_previous(self):
        parsed_args = parse_arguments(
            [
                '--config_file', 'config.ini',
                '--start_date', '2023-01-01',
                '--no_previous',
            ]
        )
        assert parsed_args.config_file == 'config.ini'
        assert parsed_args.start_date == '2023-01-01'
        assert parsed_args.no_previous is True
        assert parsed_args.threshold is False
        assert parsed_args.medium_threshold == 25

    def test_parse_threshold(self):
        parsed_args = parse_arguments(
            [
                '--config_file', 'config.ini',
                '--start_date', '2023-01-01',
                '--threshold',
            ]
        )
        assert parsed_args.config_file == 'config.ini'
        assert parsed_args.start_date == '2023-01-01'
        assert parsed_args.no_previous is False
        assert parsed_args.threshold is True
        assert parsed_args.medium_threshold == 25

    def test_parse_threshold_and_value(self):
        parsed_args = parse_arguments(
            [
                '--config_file', 'config.ini',
                '--start_date', '2023-01-01',
                '--threshold',
                '--medium_threshold', '20'
            ]
        )
        assert parsed_args.config_file == 'config.ini'
        assert parsed_args.start_date == '2023-01-01'
        assert parsed_args.no_previous is False
        assert parsed_args.threshold is True
        assert parsed_args.medium_threshold == 20

class TestMain(unittest.TestCase):
    @patch('awsm.cli.mod_config')
    @patch('awsm.cli.run_awsm_daily')
    def test_main_runs_awsm_daily(
        self, mock_awsm_daily, mock_mod_config
    ):
        with patch('sys.argv', ['awsm', '-c', 'config.ini']):
            main()

        assert mock_awsm_daily.call_count == 1
        assert mock_mod_config.call_count == 0

    @patch('awsm.cli.mod_config')
    @patch('awsm.cli.run_awsm')
    @patch('awsm.cli.run_awsm_daily')
    def test_main_runs_awsm(
        self, mock_awsm_daily, mock_run_awsm, mock_mod_config
    ):
        updated_config = MagicMock()
        mock_mod_config.return_value = updated_config
        arguments = ['awsm', '-c', 'config.ini', '-sd', '2023-10-01']
        with patch('sys.argv', arguments):
            main()

        assert mock_mod_config.call_count == 1
        assert mock_run_awsm.call_count == 1
        assert mock_awsm_daily.call_count == 0

        assert mock_mod_config.call_args[0][0] == 'config.ini'
        assert mock_mod_config.call_args[0][1] == '2023-10-01'

        assert mock_run_awsm.call_args[0][0] == updated_config
