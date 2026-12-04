####################
iSnobal model output
####################

AWSM supports writing the iSnobal snow state and energy balance outputs in one of two formats:

``netcdf``
  The default. Each run writes ``snow.nc`` and ``em.nc`` into its run folder.

``zarr``
  All runs of a water year write into one Zarr store, ``pysnobal.zarr``, managed with `Icechunk`_.


*************
Configuration
*************

Set the output in the ``[awsm system]`` section:

``output_format``
  ``netcdf`` or ``zarr``. Default: ``netcdf``.

``output_frequency``
  Hours between outputs. Default: ``24``. AWSM runs one day at a time and always writes the model
  state of the last hour of each day (23:00).

``variables``
  Variables to write. Default: all variables in the table below.

``snow_name`` and ``em_name``
  NetCDF file names without ``.nc``. Default: ``snow`` and ``em``.

``zarr_store``
  Zarr store name. Default: ``pysnobal.zarr``.

Example:

.. code-block:: ini

  [awsm system]
  output_format:     zarr
  output_frequency:  24
  variables:         thickness, specific_mass


*******
Outputs
*******

The ``[paths]`` section sets the output location for a model run.

.. important:: ``basin`` and ``project_name`` cannot contain spaces.

.. code-block:: ini

  [paths]
  path_dr:       /data/isnobal
  basin:         tuolumne
  project_name:  operational

``path_dr``
  Base folder for all model runs. It must exist.

``basin``
  Basin name.

``project_name``
  Project name. Intended to run different scenarios under one basin.

Files are written under ``<path_dr>/<basin>/wy<YYYY>/<project_name>/``, for water year 2025 here
``/data/isnobal/tuolumne/wy2025/operational/``:

* NetCDF: ``run<date>/snow.nc`` and ``run<date>/em.nc`` for each run.
* Zarr: ``pysnobal.zarr`` for the water year.

Each variable is a grid over the model domain with the dimensions ``time``, ``y`` and ``x``. ``x``
and ``y`` are the coordinates of the topo file in meters. ``time`` uses the ``time_zone`` of the
``[time]`` section. Values are 32-bit floats rounded to 4 decimal places.

NetCDF splits the variables into ``snow.nc`` and ``em.nc``. Zarr holds all of them in one store.

====================  =========  ===================================  ===========
Variable              Units      Description                          NetCDF file
====================  =========  ===================================  ===========
``thickness``         m          Snow depth                           ``snow.nc``
``snow_density``      kg m-3     Average snow density                 ``snow.nc``
``specific_mass``     kg m-2     Snow water equivalent (SWE)          ``snow.nc``
``liquid_water``      kg m-2     Liquid water in the snowcover        ``snow.nc``
``temp_surf``         C          Surface layer temperature            ``snow.nc``
``temp_lower``        C          Lower layer temperature              ``snow.nc``
``temp_snowcover``    C          Snowcover temperature                ``snow.nc``
``thickness_lower``   m          Lower layer thickness                ``snow.nc``
``water_saturation``  percent    Liquid water saturation              ``snow.nc``
``net_rad``           W m-2      Average net all-wave radiation       ``em.nc``
``sensible_heat``     W m-2      Average sensible heat transfer       ``em.nc``
``latent_heat``       W m-2      Average latent heat exchange         ``em.nc``
``snow_soil``         W m-2      Average snow and soil heat exchange  ``em.nc``
``precip_advected``   W m-2      Average heat advected by precip      ``em.nc``
``sum_EB``            W m-2      Average sum of the energy balance    ``em.nc``
``evaporation``       kg m-2     Total evaporation                    ``em.nc``
``snowmelt``          kg m-2     Total snowmelt                       ``em.nc``
``SWI``               kg m-2     Total surface water input            ``em.nc``
``cold_content``      J m-2      Snowcover cold content               ``em.nc``
====================  =========  ===================================  ===========

Use lowercase names in ``variables``, such as ``sum_eb`` and ``swi``.


**********
References
**********

.. _Icechunk: https://icechunk.io/

.. target-notes::
