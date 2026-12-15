from datetime import datetime
from pathlib import Path

import numpy as np
import xarray as xr
from icechunk import Repository, local_filesystem_storage, set_logs_filter
from icechunk.xarray import to_icechunk
from smrf.output.output_netcdf import OutputNetcdf
from smrf.utils.spatialnc import add_proj_from_file
from zarr.codecs.numcodecs import Quantize
from zarr.errors import GroupNotFoundError

from awsm.interface.pysnobal_output import (
    EM_VARIABLES,
    INITIAL_STATE_VARIABLES,
    PREVIOUS_STATE_OFFSET,
    SNOW_VARIABLES,
    VARIABLE_DTYPE,
    X_ATTRIBUTES,
    Y_ATTRIBUTES,
    remove_timezone,
)

# Hide the warning that local file storage is not safe for concurrent commits
set_logs_filter("icechunk_arrow_object_store=error")


class ZarrOutput:
    """
    Write selected PySnobal variables to one Icechunk repository.

    Parameters
    ----------
    model_init : dict
        Model initialization grid containing x and y coordinates.
    start_date : datetime
        Run start time, used for the time units of a new repository and
        the commit message.
    myawsm
        AWSM instance
    """

    OUTPUT_FORMAT = "zarr"
    INIT_TYPE = "zarr_out"
    DEFAULT_CHUNK_SIZE = 512

    ICECHUNK_BRANCH = "main"

    def __init__(
        self,
        model_init: dict,
        start_date: datetime,
        myawsm,
    ) -> None:
        # Repository and the transaction of this run
        self.store = Path(myawsm.path_wy) / myawsm.zarr_store
        self._repository = None
        self._session = None
        # Times already stored in the repository
        self._stored_times = None

        # Model run period
        self.start_date = start_date
        self.end_date = myawsm.end_date

        # Grid coordinates and their metadata
        self.y = model_init["y"]
        self.x = model_init["x"]
        self.time_attrs = {
            "time_zone": str(myawsm.tzinfo).lower(),
        }
        self.projection_attrs = add_proj_from_file(myawsm.topo.topoConfig["filename"])

        # Selected output variables from the .ini
        self.variables = {
            name: spec.attributes
            for name, spec in {**SNOW_VARIABLES, **EM_VARIABLES}.items()
            if name.lower() in myawsm.pysnobal_output_vars
        }

    def create(self) -> ZarrOutput:
        """
        Open the Icechunk repository and start the transaction for this run.
        This also creates the repository if there is none.

        Returns
        -------
        ZarrOutput
            Output instance ready for timestep writes.
        """
        if self.store.exists():
            self._repository = Repository.open(
                local_filesystem_storage(str(self.store))
            )
            try:
                with xr.open_zarr(
                    self._repository.readonly_session(branch=self.ICECHUNK_BRANCH).store
                ) as dataset:
                    self._stored_times = set(dataset["time"].values)
            except GroupNotFoundError:
                pass
        else:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            self._repository = Repository.create(
                local_filesystem_storage(str(self.store))
            )

        self._session = self._repository.writable_session(self.ICECHUNK_BRANCH)
        return self

    @staticmethod
    def get_previous_state(
        store: str | Path,
        start_date: datetime,
    ) -> xr.Dataset:
        """
        Select the snow state one hour before the start date.

        Parameters
        ----------
        store : str or pathlib.Path
            Icechunk repository path.
        start_date : datetime
            Requested model start time.

        Returns
        -------
        xarray.Dataset
            Loaded snow state one hour before the start date.

        Raises
        ------
        ValueError
            If the repository has no snow state one hour before the start date.
        """
        previous_time = remove_timezone(start_date) - PREVIOUS_STATE_OFFSET

        with ZarrOutput.open_dataset(store) as dataset:
            if previous_time not in dataset.indexes["time"]:
                raise ValueError(
                    f"No snow state at {previous_time} in {store} to continue from"
                )

            return dataset[list(INITIAL_STATE_VARIABLES)].sel(time=previous_time).load()

    @staticmethod
    def open_dataset(store: str | Path) -> xr.Dataset:
        """
        Open the latest Icechunk snapshot as an Xarray dataset.

        Parameters
        ----------
        store : str or pathlib.Path
            Icechunk repository path.

        Returns
        -------
        xarray.Dataset
            Dataset backed by the latest snapshot on the main branch.
        """
        repository = Repository.open(local_filesystem_storage(str(store)))
        return xr.open_zarr(
            repository.readonly_session(branch=ZarrOutput.ICECHUNK_BRANCH).store
        )

    def append(
        self,
        snow: dict,
        em: dict,
        timestep: datetime,
    ) -> None:
        """
        Write one model timestep to the current session transaction.

        Parameters
        ----------
        snow : dict
            Snow-state variables for the timestep.
        em : dict
            Energy-balance variables for the timestep.
        timestep : datetime
            Model timestep to write.
        """
        output = self._prepare_write({**snow, **em}, timestep)
        time = output["time"].values[0]

        if self._stored_times is None:
            write_args = self._initialize_args()
            self._stored_times = set()
        else:
            # Static variables are stored with the first write. Region writes
            # require all variables to have the time dimension.
            output = output.drop_vars(["projection", "x", "y"])

            if time in self._stored_times:
                write_args = {"region": "auto"}
            else:
                write_args = {"mode": "a", "append_dim": "time"}

        to_icechunk(output, self._session, **write_args)
        self._stored_times.add(time)

    def close(self) -> None:
        """
        Commit the run output transaction and release resources.
        """
        start = self.start_date.strftime("%Y-%m-%d %H:%M")
        end = self.end_date.strftime("%Y-%m-%d %H:%M")
        self._session.commit(f"Update PySnobal output from {start} to {end}")

        self._session = None
        self._repository = None

    def _prepare_write(
        self,
        step_vars: dict,
        timestep: datetime,
    ) -> xr.Dataset:
        """
        Prepare a dataset to write for one model timestep.

        Parameters
        ----------
        step_vars : dict
            Snow-state and energy-balance variables for the timestep.
        timestep : datetime
            Model timestep of the variables.

        Returns
        -------
        xarray.Dataset
            Output dataset ready to be written
        """
        output_variables = {
            name: (
                ("time", "y", "x"),
                np.asarray(step_vars[name], dtype=VARIABLE_DTYPE)[np.newaxis],
            )
            for name in self.variables
        }

        output = xr.Dataset(
            output_variables,
            coords={
                "time": [remove_timezone(timestep).to_datetime64()],
                "y": np.asarray(self.y, dtype=VARIABLE_DTYPE),
                "x": np.asarray(self.x, dtype=VARIABLE_DTYPE),
            },
        )
        output.time.attrs = self.time_attrs
        output.y.attrs = Y_ATTRIBUTES
        output.x.attrs = X_ATTRIBUTES
        output["projection"] = xr.DataArray(
            np.int8(0),
            attrs=self.projection_attrs,
        )
        for name, metadata in self.variables.items():
            output[name].attrs = {
                **metadata,
                "grid_mapping": "projection",
            }

        return output

    def _initialize_args(self) -> dict:
        """
        Build write arguments for the first write to the repository.

        Returns
        -------
        dict
            Write mode and per-variable encoding for ``to_icechunk``.
        """
        chunk_size = (
            1,
            min(self.DEFAULT_CHUNK_SIZE, self.y.shape[0]),
            min(self.DEFAULT_CHUNK_SIZE, self.x.shape[0]),
        )
        encoding = {
            name: {
                "dtype": VARIABLE_DTYPE,
                "chunks": chunk_size,
                "filters": [
                    Quantize(
                        digits=OutputNetcdf.LEAST_SIGNIFICANT_DIGITS,
                        dtype=VARIABLE_DTYPE,
                    )
                ],
            }
            for name in self.variables
        }
        encoding["time"] = {
            "units": f"hours since {remove_timezone(self.start_date)}",
            "calendar": "standard",
        }
        return {
            "mode": "w",
            "encoding": encoding,
        }
