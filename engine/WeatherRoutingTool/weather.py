"""Weather functions."""
import logging
import os
import time
from datetime import datetime, timedelta
from math import ceil

import matplotlib.pyplot as plt
import numpy as np
import xarray as xr
from scipy.interpolate import RegularGridInterpolator

import WeatherRoutingTool.utils.formatting as form
from WeatherRoutingTool.utils.maps import Map
from WeatherRoutingTool.utils.unit_conversion import (check_dataset_spacetime_consistency, convert_nptd64_to_ints,
                                                      round_time)

logger = logging.getLogger('WRT.weather')

UNITS_DICT = {
    'Pressure_reduced_to_MSL_msl': ['Pa'],
    'so': ['1e-3'],
    'Temperature_surface': ['K'],
    'thetao': ['degrees_C', '°C'],
    'u-component_of_wind_height_above_ground': ['m s-1', 'm/s'],
    'v-component_of_wind_height_above_ground': ['m s-1', 'm/s'],
    'utotal': ['m s-1', 'm/s'],
    'vtotal': ['m s-1', 'm/s'],
    'VHM0': ['m'],
    'VMDR': ['degree'],
    'VTPK': ['s']
}


class WeatherCond:
    time_steps: int
    time_res: timedelta
    time_start: datetime
    time_end: timedelta
    map_size: Map
    ds: xr.Dataset

    def __init__(self, time, hours, time_res):
        form.print_line()
        logger.info('Initialising weather')

        self.time_res = time_res
        self.time_start = time
        self.time_end = time + timedelta(hours=hours)

        time_passed = self.time_end - self.time_start
        self.time_steps = int(time_passed.total_seconds() / self.time_res.total_seconds())

        logger.info(form.get_log_step('forecast from ' + str(self.time_start) + ' to ' + str(self.time_end), 1))
        logger.info(form.get_log_step('nof time steps ' + str(self.time_steps), 1))
        form.print_line()

    @property
    def time_res(self):
        return self._time_res

    @time_res.setter
    def time_res(self, value):
        if (value < 1):
            raise ValueError('Resolution below 1h not possible')
        self._time_res = timedelta(hours=value)
        logger.info(form.get_log_step('time resolution: ' + str(self._time_res) + ' hours', 1))

    @property
    def time_start(self):
        return self._time_start

    @time_start.setter
    def time_start(self, value):
        rounded_time = value - self.time_res / 2
        rounded_time = round_time(rounded_time, int(self.time_res.total_seconds()))
        self._time_start = rounded_time

    @property
    def time_end(self):
        return self._time_end

    @time_end.setter
    def time_end(self, value):
        rounded_time = value + self.time_res / 2
        rounded_time = round_time(rounded_time, int(self.time_res.total_seconds()))
        self._time_end = rounded_time

    def check_units(self):
        for var_name, data_array in self.ds.data_vars.items():
            if var_name in UNITS_DICT:
                if 'units' not in data_array.attrs:
                    logger.warning(f"Weather data variable '{var_name}' has no 'units' attribute.")
                else:
                    unit = data_array.attrs['units']
                    if unit not in UNITS_DICT[var_name]:
                        logger.warning(f"Weather data variable '{var_name}' has the wrong unit '{unit}', "
                                       f"should be one of '{UNITS_DICT[var_name]}'.")
            else:
                logger.warning(f"Weather data variable '{var_name}' found, but not expected. Will be ignored.")

    def set_map_size(self, map):
        self.map_size = map

    def get_map_size(self):
        return self.map_size

    def read_dataset(self, filepath=None):
        pass


class WeatherCondFromFile(WeatherCond):
    wind_functions: None
    wind_vectors: None

    def __init__(self, time, hours, time_res):
        super().__init__(time, hours, time_res)

    def read_dataset(self, filepath=None):
        if filepath is None:
            raise RuntimeError("filepath must not be None for data_mode = 'from_file'")
        logger.info(form.get_log_step('Reading dataset from' + str(filepath), 1))
        self.ds = xr.open_dataset(filepath)  # self.ds = self.manipulate_dataset()


