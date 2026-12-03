import netCDF4 as nc
import numpy as np
from inicheck.tools import cast_all_variables
from smrf.output.output_netcdf import OutputNetcdf

from awsm.framework.framework import run_awsm
from awsm.interface.pysnobal_output import (
    EM_VARIABLES,
    SNOW_VARIABLES,
    X_ATTRIBUTES,
    Y_ATTRIBUTES,
)
from awsm.interface.pysnobal_zarr import ZarrOutput
from awsm.tests.awsm_test_case_lakes import AWSMTestCaseLakes


class TestLakes(AWSMTestCaseLakes):
    """
    Testing using Lakes:
        - ipysnobal
        - initialize from snow.nc file
        - loading from netcdf
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.gold_dir = cls.basin_dir.joinpath("gold_hrrr")

        cls.output_path = cls.basin_dir.joinpath(
            "output/lakes/wy2020/lakes_gold/run20191001_20191001"
        )

        run_awsm(cls.run_config)

    def test_snow_nc(self):
        self.compare_netcdf_files(
            "snow.nc",
            list(SNOW_VARIABLES),
        )

    def test_em_nc(self):
        self.compare_netcdf_files(
            "em.nc",
            list(EM_VARIABLES),
        )

    def test_coordinate_attributes(self):
        for filename in ("snow.nc", "em.nc"):
            with nc.Dataset(self.output_path / filename) as output:
                for name, attributes in (
                    ("x", X_ATTRIBUTES),
                    ("y", Y_ATTRIBUTES),
                ):
                    for attribute, value in attributes.items():
                        self.assertEqual(
                            output.variables[name].getncattr(attribute),
                            value,
                        )


class TestLakesZarr(AWSMTestCaseLakes):
    """
    Run with Zarr as output format
    """

    @classmethod
    def configure(cls):
        config = cls.base_config_copy()
        config.raw_cfg["awsm system"]["output_format"] = (
            ZarrOutput.OUTPUT_FORMAT
        )
        config.raw_cfg["awsm system"]["log_to_file"] = True
        config.apply_recipes()
        cls.run_config = cast_all_variables(config, config.mcfg)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.gold_dir = cls.basin_dir.joinpath("gold_hrrr")
        cls.output_path = cls.basin_dir.joinpath(
            "output/lakes/wy2020/lakes_gold/run20191001_20191001"
        )
        cls.zarr_store = cls.output_path.parent / "pysnobal.zarr"

        run_awsm(cls.run_config)
        cls.zarr_output = ZarrOutput.open_dataset(cls.zarr_store)

    @classmethod
    def tearDownClass(cls):
        cls.zarr_output.close()
        super().tearDownClass()

    def compare_zarr_file(self, filename, output_variables):
        gold = nc.Dataset(self.gold_dir / filename)
        gold.set_always_mask(False)

        for variable in output_variables:
            self.assertIn(variable, self.zarr_output)
            for attribute in ("units", "description"):
                self.assertIn(
                    attribute,
                    self.zarr_output[variable].attrs,
                )
                self.assertEqual(
                    self.zarr_output[variable].attrs[attribute],
                    getattr(gold.variables[variable], attribute),
                )
            for time_index in range(len(gold.variables[variable])):
                np.testing.assert_allclose(
                    self.zarr_output[variable][time_index].values,
                    gold.variables[variable][time_index],
                    rtol=self.VARIABLE_TOLERANCE,
                    atol=10 ** -OutputNetcdf.LEAST_SIGNIFICANT_DIGITS,
                    err_msg=(
                        f"Variable: {variable} at time slice "
                        f"{time_index} did not match gold standard"
                    ),
                )

    def test_snow_output(self):
        self.compare_zarr_file(
            "snow.nc",
            list(SNOW_VARIABLES),
        )

    def test_energy_output(self):
        self.compare_zarr_file(
            "em.nc",
            list(EM_VARIABLES),
        )
