import copy
import logging
import math
import os
import sys

import datetime
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import xarray as xr
from astropy import units as u

# import mariPower
import WeatherRoutingTool.utils.formatting as form
import WeatherRoutingTool.utils.unit_conversion as units
# from mariPower import __main__
from WeatherRoutingTool.ship.ship_config import ShipConfig
from WeatherRoutingTool.ship.shipparams import ShipParams

logger = logging.getLogger('WRT.ship')


# Boat: Main class for boats. Classes 'Tanker' and 'SailingBoat' derive from it
# Tanker: implements interface to mariPower package which is used for power estimation.

class Boat:
    speed: float  # boat speed in m/s
    weather_path: str  # path to netCDF containing weather data

    def __init__(self, init_mode='from_file', file_name=None, config_dict=None):
        config_obj = None
        if init_mode == "from_file":
            config_obj = ShipConfig(file_name=file_name)
        else:
            config_obj = ShipConfig(init_mode='from_dict', config_dict=config_dict)

        self.speed = config_obj.BOAT_SPEED * u.meter / u.second
        self.under_keel_clearance = config_obj.BOAT_UNDER_KEEL_CLEARANCE * u.meter
        self.draught_aft = config_obj.BOAT_DRAUGHT_AFT * u.meter
        self.draught_fore = config_obj.BOAT_DRAUGHT_FORE * u.meter

    def get_required_water_depth(self):
        needs_water_depth = max(self.draught_aft, self.draught_fore) + self.under_keel_clearance
        return needs_water_depth.value

    def get_ship_parameters(self, courses, lats, lons, time, speed=None, unique_coords=False):
        pass

    def get_boat_speed(self):
        return self.speed

    def print_init(self):
        pass

    def set_boat_speed(self, speed):
        self.speed = speed

    def evaluate_weather(self, ship_params, lats, lons, time):
        from reliability import wave_angle
        weather_data = self.weather_grid()
        weather = self.weather_at(lats, lons, time)
        from environment import WIND
        for name in WIND:
            var = weather[name]
            missing = np.flatnonzero(~np.isfinite(var.values))
            if missing.size:
                i = missing[0]
                raise ValueError(f"气象数据缺测，变量 {name}，纬度 {lats[i]:.5f}，经度 {lons[i]:.5f}，"
                                 f"时间 {time[i]} UTC。请将航点移至数据完整的海域。")
        wave_period, wave_height = weather.VTPK.values, weather.VHM0.values
        u_wind_speed = weather['u-component_of_wind_height_above_ground'].values
        v_wind_speed = weather['v-component_of_wind_height_above_ground'].values
        u_currents, v_currents = weather.utotal.values, weather.vtotal.values
        pressure = weather.Pressure_reduced_to_MSL_msl.values
        air_temperature = weather.Temperature_surface.values
        salinity, water_temperature = weather.so.values, weather.thetao.values
        ship_params.wave_direction = wave_angle(weather.VMDR.values, weather.VMDR.attrs.get('units'))
        ship_params.wave_period = np.array(wave_period, dtype='float32') * u.second
        ship_params.wave_height = np.array(wave_height, dtype='float32') * u.meter
        ship_params.u_wind_speed = np.array(u_wind_speed, dtype='float32') * u.meter / u.second
        ship_params.v_wind_speed = np.array(v_wind_speed, dtype='float32') * u.meter / u.second
        ship_params.v_currents = np.array(v_currents, dtype='float32') * u.meter / u.second
        ship_params.u_currents = np.array(u_currents, dtype='float32') * u.meter / u.second
        ship_params.pressure = np.array(pressure, dtype='float32') * u.kg / (u.meter * u.second ** 2)
        ship_params.air_temperature = np.array(air_temperature, dtype='float32') * u.Kelvin
        ship_params.air_temperature = ship_params.air_temperature.to(u.deg_C, equivalencies=u.temperature())
        ship_params.salinity = np.array(salinity, dtype='float32') * 0.001 * u.dimensionless_unscaled
        ship_params.water_temperature = np.array(water_temperature, dtype='float32') * u.deg_C

        return ship_params

    def weather_grid(self):
        from environment import weather
        return weather(self.weather_path)

    def weather_at(self, lat, lon, time, mask=False):
        ds = self.weather_grid()
        if mask:
            from environment import coverage
            return coverage(ds,lat,lon,time)[0]
        query = dict(latitude=np.asarray(lat), longitude=np.asarray(lon),
                     time=np.asarray(time, dtype='datetime64[ns]'))
        valid = np.ones(len(lat), dtype=bool)
        for name, values in query.items():
            axis = ds[name].values
            valid &= (values >= axis.min()) & (values <= axis.max())
        if not mask and not valid.all():
            i = np.flatnonzero(~valid)[0]
            raise ValueError(f"超出气象覆盖，纬度 {lat[i]}，经度 {lon[i]}，时间 {time[i]} UTC。"
                             f"可用时段 {ds.time.values.min()} 至 {ds.time.values.max()} UTC。")
        selected = ds.sel({k:xr.DataArray(v, dims='point') for k,v in query.items()}, method='nearest')
        from environment import WIND, AUX, wind_at
        for k,values in zip(WIND,wind_at(ds,lat,lon,time)):
            selected[k]=('point',values)
        for k,unit in AUX.items():
            if k not in selected:selected[k]=('point',np.full(len(lat),np.nan),{'units':unit})
        return selected

    def approx_weather(self, var, lats, lons, time, height=None, depth=None):
        for key, val in [('latitude', lats), ('longitude', lons), ('time', np.datetime64(time))]:
            if not var[key].values.min() <= val <= var[key].values.max():
                raise ValueError('Outside weather grid')
        ship_var = var.sel(latitude=lats, longitude=lons, time=time, method='nearest', drop=False)
        if height:
            ship_var = ship_var.sel(height_above_ground=height, method='nearest', drop=False)
        if depth:
            ship_var = ship_var.sel(depth=depth, method='nearest', drop=False)
        ship_var = ship_var.to_numpy()
        if not np.isfinite(ship_var).all():
            raise ValueError('Missing weather')

        return ship_var

    def load_data(self):
        pass


class DirectPowerBoat(Boat):
    """
        estimates power & fuel consumption based on the so-called Direct Power Method

        The following approximations are used:
            - a fixed working point of 75% SMCR power and an average ship speed is assumed
              (Currently it is only possible to travel at this fixed working point. No deviating speeds can be set.)
            - additional power and fuel consumption is derived from added resistances of the environmental conditions
            - currently only the wind resistance is considered; the wind resistance coefficient is calculated using
              the Fujiwara approximation

            Returns:
                ship_params  - ShipParams object containing ship parameters like power consumption and fuel rate
    """

    power_at_sp: float  # power at the service propulsion point
    eta_prop: float  # propulsion efficiency
    overload_factor: float  # overload factor
    head_wind_coeff: float  # wind coefficient for head wind (psi = 0°)
    fuel_rate: float  # fuel rate

    # ship geometry
    Axv: float
    Ayv: float
    Aod: float
    length: float
    breadth: float
    hs1: float
    hs2: float
    ls1: float
    ls2: float
    bs1: float
    cmc: float
    hbr: float
    hc: float

    air_mass_density: float  # air mass density

    def __init__(self, init_mode='from_file', file_name=None, config_dict=None):
        super().__init__(init_mode, file_name, config_dict)
        config_obj = None
        if init_mode == "from_file":
            config_obj = ShipConfig(file_name=file_name)
        else:
            config_obj = ShipConfig(init_mode='from_dict', config_dict=config_dict)
        config_obj.print()

        # mandatory parameters for direct power method
        # determine power at the service propulsion point i.e. 'subtract' 15% sea and 10% engine margin
        self.power_at_sp = config_obj.BOAT_SMCR_POWER * u.kiloWatt
        self.max_power = self.power_at_sp.to(u.Watt)
        self.power_at_sp = self.power_at_sp.to(u.Watt) * 0.75

        self.eta_prop = config_obj.BOAT_PROPULSION_EFFICIENCY
        self.overload_factor = config_obj.BOAT_OVERLOAD_FACTOR
        self.head_wind_coeff = 1

        self.Axv = config_obj.BOAT_AXV * u.meter * u.meter
        self.Ayv = config_obj.BOAT_AYV * u.meter * u.meter
        self.Aod = config_obj.BOAT_AOD * u.meter * u.meter
        self.length = config_obj.BOAT_LENGTH * u.meter
        self.breadth = config_obj.BOAT_BREADTH * u.meter
        self.hs1 = config_obj.BOAT_HS1 * u.meter
        self.hs2 = config_obj.BOAT_HS2 * u.meter
        self.ls1 = config_obj.BOAT_LS1 * u.meter
        self.ls2 = config_obj.BOAT_LS2 * u.meter
        self.bs1 = config_obj.BOAT_BS1 * u.meter
        self.cmc = config_obj.BOAT_CMC * u.meter
        self.hbr = config_obj.BOAT_HBR * u.meter
        self.hc = config_obj.BOAT_HC * u.meter
        self.fuel_rate = config_obj.BOAT_FUEL_RATE * u.gram / (u.kiloWatt * u.hour)
        self.fuel_rate = self.fuel_rate.to(u.kg / (u.Watt * u.second))

        self.weather_path = config_obj.WEATHER_DATA
        self.air_mass_density = config_obj.AIR_MASS_DENSITY * u.kg / (u.meter * u.meter * u.meter)

    def load_data(self):
        self.calculate_ship_geometry()
        self.calculate_head_wind_coeff()

        logger.info(form.get_log_step('The boat speed provided is assumed to be the speed that corresponds '
                                      'to 75% SMCR power.'))

    def set_optional_parameter(self, par_string, par):
        approx_pars = {
            'hs1': 0.2 * self.hbr,
            'ls1': 0.2 * self.length,
            'hs2': 0.1 * self.hbr,
            'ls2': 0.3 * self.length,
            'cmc': -0.035 * self.length,
            'bs1': 0.9 * self.breadth,
            'hc': 10 * u.meter
        }
        if par < 0:
            par = approx_pars[par_string]
        return par

    def calculate_ship_geometry(self):
        # check for provided parameters
        self.hs1 = self.set_optional_parameter('hs1', self.hs1)
        self.ls1 = self.set_optional_parameter('ls1', self.ls1)
        self.hs2 = self.set_optional_parameter('hs2', self.hs2)
        self.ls2 = self.set_optional_parameter('ls2', self.ls2)
        self.cmc = self.set_optional_parameter('cmc', self.cmc)
        self.bs1 = self.set_optional_parameter('bs1', self.bs1)
        self.hc = self.set_optional_parameter('hc', self.hc)

        if self.Axv < 0:
            self.Axv = self.hbr * self.breadth + self.hs1 * self.bs1 - self.hs1 * self.breadth
        if self.Ayv < 0:
            self.Ayv = (self.hs1 * self.ls1 + self.hs2 * self.ls2 + self.hbr * self.length - 1 / 2 * self.hbr * self.hbr
                        - self.hs1 * self.length)
        if self.Aod < 0:
            self.Aod = self.hs1 * self.ls1 + self.hs2 * self.ls2

    def calculate_head_wind_coeff(self):
        """
            calculate wind coefficient for head wind (psi = 0°)
        """
        wind_fac = self.get_wind_factors_small_angle(0)
        self.head_wind_coeff = self.get_wind_coeff(0, wind_fac['CLF'], wind_fac['CXLI'], wind_fac['CALF'])

    def evaluate_resistance(self, ship_params, courses):
        r_wind = self.get_wind_resistance(ship_params.u_wind_speed, ship_params.v_wind_speed, courses)
        r_waves = self.get_wave_resistance(ship_params, ship_params.wave_height, ship_params.wave_direction,
                                           ship_params.wave_period)
        ship_params.r_wind = r_wind["r_wind"]
        ship_params.r_waves = r_waves

        return ship_params

    def get_wind_dir(self, u_wind_speed, v_wind_speed):
        """
            calculate true wind direction in degree from u and v
        """
        wind_dir = (180 * u.degree + 180 * u.degree / math.pi * np.arctan2(u_wind_speed.value, v_wind_speed.value)) % (
                360 * u.degree)
        return wind_dir

    def get_signed_relative_wind_dir(self, ang_boat, ang_wind):
        from reliability import signed_wind
        return signed_wind(ang_boat, ang_wind)

    def get_relative_wind_dir(self, ang_boat, ang_wind):
        """
            calculate relative wind direction [0°,180°] between ship course and true wind direction

            - head wind: 0°
            - tail wind: 180°
        """

        delta_ang = ang_wind - ang_boat

        delta_ang[delta_ang < 0 * u.degree] = abs(delta_ang[delta_ang < 0 * u.degree])
        delta_ang[delta_ang > 180 * u.degree] = abs(360 * u.degree - delta_ang[delta_ang > 180 * u.degree])

        return delta_ang

    def get_apparent_wind(self, true_wind_speed, true_wind_angle):
        """Symmetric angle from bow. Avoid cancellation and inverse-sine domain errors."""
        unit = u.m/u.s
        speed = np.asarray(true_wind_speed.to_value(unit), dtype=np.float64)
        angle = np.asarray(true_wind_angle.to_value(u.rad), dtype=np.float64)
        ship = float(self.speed.to_value(unit))
        if not np.isfinite(ship) or ship < 0:
            raise ValueError(f"视风计算的船速无效，船速 {ship} m/s")
        invalid = ~np.isfinite(speed) | (speed < 0) | ~np.isfinite(angle)
        if np.any(invalid):
            idx = np.flatnonzero(invalid)[0]
            v, a = np.broadcast_arrays(speed, angle)
            raise ValueError(f"视风输入无效，候选索引 {idx}，真风速 {v.flat[idx]} m/s，"
                             f"相对风角 {np.degrees(a.flat[idx])}°。请核对风场和航向。")
        along = ship + speed*np.cos(angle)
        across = np.abs(speed*np.sin(angle))
        magnitude = np.hypot(along, across)
        # Wind and ship velocities cancel for an equal-speed following wind.
        calm = magnitude <= 8*np.finfo(float).eps*np.maximum(ship, speed)
        psi = np.where(calm, 0., np.degrees(np.arctan2(across, along)))
        return {'app_wind_speed': np.where(calm, 0., magnitude)*unit,
                'app_wind_angle': psi*u.deg}

    def get_wind_factors_small_angle(self, psi):
        """
            calculate factors CLF, CXLI and CALF for psi < 90°
        """
        beta10 = 0.922
        beta11 = -0.507
        beta12 = -1.162
        delta10 = -0.458
        delta11 = -3.245
        delta12 = 2.313
        eta10 = 0.585
        eta11 = 0.906
        eta12 = -3.239

        CLF = -99
        CXLI = -99
        CALF = -99

        CLF = beta10 + beta11 * self.Ayv / (self.length * self.breadth) + beta12 * self.cmc / self.length
        CXLI = delta10 + delta11 * self.Ayv / (self.length * self.hbr) + delta12 * self.Axv / (self.breadth * self.hbr)
        CALF = eta10 + eta11 * self.Aod / self.Ayv + eta12 * self.breadth / self.length

        return {'CLF': CLF, 'CXLI': CXLI, 'CALF': CALF}

    def get_wind_factors_large_angle(self, psi):
        """
            calculate factors CLF, CXLI and CALF for psi > 90°
        """

        beta20 = -0.018
        beta21 = 5.091
        beta22 = -10.367
        beta23 = 3.011
        beta24 = 0.341
        delta20 = 1.901
        delta21 = -12.727
        delta22 = -24.407
        delta23 = 40.310
        delta24 = 5.481
        eta20 = 0.314
        eta21 = 1.117

        CLF = -99
        CXLI = -99
        CALF = -99

        CLF = beta20 + beta21 * self.breadth / self.length + beta22 * self.hc / self.length + beta23 * self.Aod / (
                self.length * self.length) + beta24 * self.Axv / (self.breadth * self.breadth)
        CXLI = (delta20 + delta21 * self.Ayv / (
                self.length * self.hbr) + delta22 * self.Axv / self.Ayv + delta23 * self.breadth / self.length + delta24
                * self.Axv / (self.breadth * self.hbr))
        CALF = eta20 + eta21 * self.Aod / self.Ayv

        return {'CLF': CLF, 'CXLI': CXLI, 'CALF': CALF}

    def get_wind_coeff(self, psi_deg, CLF, CXLI, CALF):
        """
            calculate wind coefficient C_AA
        """

        psi = np.deg2rad(psi_deg)

        sinpsi = np.sin(psi)
        cospsi = np.cos(psi)

        CAA = (CLF * cospsi +
               CXLI * (sinpsi - 1 / 2 * sinpsi * cospsi * cospsi) *
               sinpsi * cospsi + CALF * sinpsi * cospsi * cospsi * cospsi)

        return CAA

    def get_wind_resistance(self, u_wind_speed, v_winds_speed, courses):
        """
            calculate wind resistance r_wind
        """

        wind_fac = None
        wind_coeff_arr = []

        true_wind_speed = np.sqrt(
            u_wind_speed.value * u_wind_speed.value + v_winds_speed.value * v_winds_speed.value) * u.meter / u.second

        true_wind_dir = self.get_wind_dir(u_wind_speed, v_winds_speed)
        true_wind_dir = self.get_relative_wind_dir(courses, true_wind_dir)
        apparent_wind = self.get_apparent_wind(true_wind_speed, true_wind_dir)

        # The two geometry factors are independent of psi.
        psi = apparent_wind['app_wind_angle'].value
        small = self.get_wind_coeff(psi, **self.get_wind_factors_small_angle(0))
        large = self.get_wind_coeff(psi, **self.get_wind_factors_large_angle(180))
        wind_coeff_arr = np.where(psi < 90, small, np.where(psi > 90, large, (small+large)/2))
        r_wind = (1 / 2 * self.air_mass_density * wind_coeff_arr * self.Axv * apparent_wind['app_wind_speed']
                  * apparent_wind['app_wind_speed'])

        return {"r_wind": r_wind.to(u.Newton), "wind_coeff": wind_coeff_arr}

    def get_wave_resistance(self, ship_params, wave_height, wave_direction, wave_period):
        """
            calculate wave resistance r_wave (not yet implemented)
        """

        n_coords = len(wave_height)
        dummy_array = np.full(n_coords, 0)
        return dummy_array * u.Newton

    def get_power(self, deltaR):
        Plin = deltaR * self.speed / self.eta_prop
        P = self.power_at_sp * (Plin + self.power_at_sp) / (Plin * self.overload_factor + self.power_at_sp)
        return P

    def get_ship_parameters(self, courses, lats, lons, time, speed=None, unique_coords=False):
        debug = False
        n_requests = len(courses)

        # initialise clean ship params object
        dummy_array = np.full(n_requests, -99)
        speed_array = np.full(n_requests, self.speed)

        ship_params = ShipParams(
            fuel_rate=dummy_array * u.kg / u.s,
            power=dummy_array * u.Watt,
            rpm=dummy_array * u.Hz,
            speed=speed_array * u.meter / u.second,
            r_wind=dummy_array * u.N,
            r_calm=dummy_array * u.N,
            r_waves=dummy_array * u.N,
            r_shallow=dummy_array * u.N,
            r_roughness=dummy_array * u.N,
            wave_height=dummy_array * u.meter,
            wave_direction=dummy_array * u.radian,
            wave_period=dummy_array * u.second,
            u_currents=dummy_array * u.meter / u.second,
            v_currents=dummy_array * u.meter / u.second,
            u_wind_speed=dummy_array * u.meter / u.second,
            v_wind_speed=dummy_array * u.meter / u.second,
            pressure=dummy_array * u.kg / u.meter / u.second ** 2,
            air_temperature=dummy_array * u.deg_C,
            salinity=dummy_array * u.dimensionless_unscaled,
            water_temperature=dummy_array * u.deg_C,
            status=dummy_array,
            message=np.full(n_requests, "")
        )
        # calculate added resistances & update ShipParams object respectively; update also for environmental conditions
        ship_params = self.evaluate_weather(ship_params, lats, lons, time)
        ship_params = self.evaluate_resistance(ship_params, courses)
        added_resistance = ship_params.r_wind + ship_params.r_waves

        P = self.get_power(added_resistance)
        ship_params.power = P
        ship_params.fuel_rate = self.fuel_rate * P

        if debug:
            ship_params.print()

        return ship_params


