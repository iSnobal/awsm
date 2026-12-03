from datetime import timedelta
from unittest.mock import MagicMock, call, patch

import pandas as pd
from inicheck.tools import cast_all_variables

import awsm
from awsm.framework.framework import AWSM
from awsm.interface.ipysnobal import PySnobal
from awsm.tests.awsm_test_case_lakes import AWSMTestCaseLakes


class TestPySnobal(AWSMTestCaseLakes):
    """
    Tests for PySnobal using the Lakes basin with a netCDF init file
    and netCDF forcing data.
    """

    def setUp(self):
        super().setUp()

        self.run_config.raw_cfg["time"]["start_date"] = "2019-10-01 00:00"
        self.run_config.raw_cfg["files"]["init_type"] = "netcdf"

        self.run_config.apply_recipes()
        run_config = cast_all_variables(self.run_config, self.run_config.mcfg)
        awsm_run = AWSM(run_config)
        self.subject = PySnobal(awsm_run)
        self.subject.initialize_ipysnobal()

    def output_times(self, frequency: int, start: str) -> list:
        """
        Run output_timestep for each hour from start to the end of 2019-10-01.

        Parameters
        ----------
        frequency : int
            Output frequency in hours.
        start : str
            First time step of the run.

        Returns
        -------
        list
            Time steps that were written to the output files.
        """
        self.subject.options["output"]["frequency"] = frequency
        self.subject.date_time = pd.date_range(
            start, "2019-10-01 23:00", freq=timedelta(minutes=60)
        )

        with patch("awsm.interface.ipysnobal.pysnobal_io.output_timestep") as mock_io:
            for index, time in enumerate(self.subject.date_time):
                self.subject.step_index = index
                self.subject.time_step = time
                self.subject.output_timestep()

        return [args[0][1] for args in mock_io.call_args_list]

    def load_first_timestep_inputs(
        self, first_time: str, init_file: str | None
    ) -> None:
        """
        Run load_first_timestep_inputs for a run with a single time step.

        Parameters
        ----------
        first_time : str
            Time step of the run.
        init_file : str or None
            Init file of the model, None when the run has none.
        """
        self.subject.date_time = [pd.Timestamp(first_time)]
        self.subject.awsm.model_init.init_file = init_file

        self.subject.load_first_timestep_inputs()

    # output_timestep

    def test_output_timestep_24hrs(self):
        output_times = self.output_times(24, "2019-10-01 00:00")

        # First and last time step
        assert output_times == list(self.subject.date_time[[0, -1]])

    def test_output_timestep_6hrs(self):
        output_times = self.output_times(6, "2019-10-01 00:00")

        assert output_times == list(self.subject.date_time[[0, 6, 12, 18, -1]])

    def test_output_timestep_last_one(self):
        output_times = self.output_times(24, "2019-10-01 10:00")

        assert output_times == [self.subject.date_time[-1]]

    def test_output_timestep_first_water_year_day(self):
        output_times = self.output_times(24, "2019-10-01 01:00")

        assert output_times == [self.subject.date_time[-1]]

    @patch("awsm.interface.ipysnobal.SMRFConnector")
    def test_load_previous_day_attributes(self, mock_smrf):
        start_date = self.subject.awsm.start_date
        end_date = self.subject.awsm.end_date
        awsm_mock = MagicMock(
            start_date=start_date,
            end_date=end_date,
        )
        self.subject.awsm = awsm_mock

        self.subject.load_previous_day()

        mock_smrf.assert_called_once_with(self.subject.awsm)
        assert awsm_mock.start_date == start_date
        assert awsm_mock.end_date == end_date
        # One for the previous day and one to set it back
        assert awsm_mock.method_calls == [
            call.set_path_output(),
            call.set_path_output(),
        ]

    @patch.object(awsm.interface.ipysnobal.SMRFConnector, "get_timestep_netcdf")
    @patch("netCDF4.Dataset")
    def test_load_previous_day_file_loading(self, mock_nc_file, _mock_smrf):
        self.subject.load_previous_day()
        # Grab the last two path elements for each opened file
        opened_files = [
            "/".join(file[0][0].rsplit("/", 2)[-2:])
            for file in mock_nc_file.call_args_list
        ]
        previous_day = "20190930"

        for forcing_data in PySnobal.FORCING_VARIABLES:
            if forcing_data == "soil_temp":
                # Soil temperature is a constant value, not a file
                continue

            file_path = f"run{previous_day}_{previous_day}/{forcing_data}.nc"
            assert file_path in opened_files, (
                f"File {file_path} not found in opened files: {opened_files}"
            )

    @patch("netCDF4.Dataset")
    @patch.object(awsm.interface.ipysnobal.SMRFConnector, "get_timestep_netcdf")
    def test_load_previous_day_data_loading(self, mock_smrf_connector, _mock_nc_file):
        mock_data = MagicMock()
        mock_smrf_connector.return_value = mock_data

        self.subject.load_previous_day()

        assert str(mock_smrf_connector.call_args[0][0]) == (
            str(pd.Timestamp("2019-09-30 23:00:00+0000"))
        )
        assert self.subject.input1 == mock_data

    @patch("netCDF4.Dataset")
    @patch.object(awsm.interface.ipysnobal.SMRFConnector, "get_timestep_netcdf")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "convert_temperatures")
    def test_load_previous_day_temperature_convert(
        self, mock_temperature, mock_smrf_connector, _mock_nc_file
    ):
        mock_data = MagicMock()
        mock_smrf_connector.return_value = mock_data

        self.subject.load_previous_day()

        mock_temperature.assert_called_once_with(mock_data)

    @patch("awsm.interface.ipysnobal.SMRFConnector")
    def test_load_previous_day_file_close(self, mock_smrf_connector):
        self.subject.load_previous_day()

        assert call().close_netcdf_files() in mock_smrf_connector.mock_calls

    @patch("netCDF4.Dataset")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "load_previous_day")
    def test_load_first_timestep_inputs_previous_day(self, mock_load_day, _mock_nc):
        self.load_first_timestep_inputs("2019-10-01 00:00", MagicMock())

        mock_load_day.assert_called_once()

    @patch("netCDF4.Dataset")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "get_timestep_inputs")
    def test_load_first_timestep_inputs_first_timestep(self, mock_timestamp, _mock_nc):
        self.load_first_timestep_inputs("2019-10-01 00:00", None)

        mock_timestamp.assert_called_once()
        assert len(self.subject.date_time) == 0

    @patch("netCDF4.Dataset")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "get_timestep_inputs")
    def test_load_first_timestep_inputs_non_zero_hour(self, mock_timestamp, _mock_nc):
        self.load_first_timestep_inputs("2019-10-01 06:00", MagicMock())

        mock_timestamp.assert_called_once()
        assert len(self.subject.date_time) == 0

    @patch.object(awsm.interface.ipysnobal.PySnobal, "run_full_timestep")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "load_first_timestep_inputs")
    @patch.object(awsm.interface.ipysnobal.PySnobal, "initialize_ipysnobal")
    def test_run_ipysnobal_file_close(self, _mock_init, _mock_inputs, _mock_step):
        self.subject.awsm.smrf_connector = MagicMock()
        self.subject.options = {"output": {"snow": MagicMock(), "em": MagicMock()}}

        self.subject.run_ipysnobal()

        self.subject.awsm.smrf_connector.close_netcdf_files.assert_called_once()
