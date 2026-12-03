from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd


@dataclass(frozen=True, slots=True)
class VariableSpec:
    """Metadata and model mapping for one PySnobal output variable."""

    units: str
    description: str
    model_name: str
    init_state: bool = False

    @property
    def attributes(self) -> dict:
        return {
            "units": self.units,
            "description": self.description,
        }


# Output variables shared by all output formats
EM_VARIABLES = {
    "net_rad": VariableSpec(
        units="W m-2",
        description="Average net all-wave radiation",
        model_name="R_n_bar",
    ),
    "sensible_heat": VariableSpec(
        units="W m-2",
        description="Average sensible heat transfer",
        model_name="H_bar",
    ),
    "latent_heat": VariableSpec(
        units="W m-2",
        description="Average latent heat exchange",
        model_name="L_v_E_bar",
    ),
    "snow_soil": VariableSpec(
        units="W m-2",
        description="Average snow/soil heat exchange",
        model_name="G_bar",
    ),
    "precip_advected": VariableSpec(
        units="W m-2",
        description="Average advected heat from precipitation",
        model_name="M_bar",
    ),
    "sum_EB": VariableSpec(
        units="W m-2",
        description="Average sum of EB terms for snowcover",
        model_name="delta_Q_bar",
    ),
    "evaporation": VariableSpec(
        units="kg m-2",
        description="Total evaporation",
        model_name="E_s_sum",
    ),
    "snowmelt": VariableSpec(
        units="kg m-2",
        description="Total snowmelt",
        model_name="melt_sum",
    ),
    "SWI": VariableSpec(
        units="kg or mm m-2",
        description="Total runoff",
        model_name="ro_pred_sum",
    ),
    "cold_content": VariableSpec(
        units="J m-2",
        description="Snowcover cold content",
        model_name="cc_s",
    ),
}

SNOW_VARIABLES = {
    "thickness": VariableSpec(
        units="m",
        description="Predicted thickness of the snowcover",
        model_name="z_s",
        init_state=True,
    ),
    "snow_density": VariableSpec(
        units="kg m-3",
        description="Predicted average snow density",
        model_name="rho",
        init_state=True,
    ),
    "specific_mass": VariableSpec(
        units="kg m-2",
        description="Predicted specific mass of the snowcover",
        model_name="m_s",
    ),
    "liquid_water": VariableSpec(
        units="kg m-2",
        description="Predicted mass of liquid water in the snowcover",
        model_name="h2o",
    ),
    "temp_surf": VariableSpec(
        units="C",
        description="Predicted temperature of the surface layer",
        model_name="T_s_0",
        init_state=True,
    ),
    "temp_lower": VariableSpec(
        units="C",
        description="Predicted temperature of the lower layer",
        model_name="T_s_l",
        init_state=True,
    ),
    "temp_snowcover": VariableSpec(
        units="C",
        description="Predicted temperature of the snowcover",
        model_name="T_s",
        init_state=True,
    ),
    "thickness_lower": VariableSpec(
        units="m",
        description="Predicted thickness of the lower layer",
        model_name="z_s_l",
    ),
    "water_saturation": VariableSpec(
        units="percent",
        description="Predicted percentage of liquid water saturation of the snowcover",
        model_name="h2o_sat",
        init_state=True,
    ),
}

INITIAL_STATE_VARIABLES = {
    name: spec.model_name
    for name, spec in SNOW_VARIABLES.items()
    if spec.init_state
}

Y_ATTRIBUTES = {
    "units": "meters",
    "description": "UTM, north south",
    "long_name": "y coordinate",
    "standard_name": "projection_y_coordinate",
}
X_ATTRIBUTES = {
    "units": "meters",
    "description": "UTM, east west",
    "long_name": "x coordinate",
    "standard_name": "projection_x_coordinate",
}

NETCDF_OUT_INIT_TYPE = "netcdf_out"

VARIABLE_DTYPE = np.dtype(np.float32).name

# Runs continue from the model state one hour before their start
PREVIOUS_STATE_OFFSET = pd.Timedelta(hours=1)


def remove_timezone(timestamp: datetime | pd.Timestamp) -> pd.Timestamp:
    """
    Return a timezone-naive timestamp for Zarr/xarray comparisons.
    """
    # Zarr encodes time as NumPy datetime64, so timezone metadata is stored
    # separately on the coordinate rather than in each timestamp.
    result = pd.Timestamp(timestamp)
    return result.tz_localize(None) if result.tz is not None else result
