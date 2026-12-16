import os
import logging

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import xarray as xr
from environment import land_at

import WeatherRoutingTool.utils.formatting as form
from WeatherRoutingTool.routeparams import RouteParams
from WeatherRoutingTool.utils.maps import Map
from WeatherRoutingTool.weather import WeatherCond

# Load the environment variables from the .env file
parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

logger = logging.getLogger("WRT.Constraints")


# Constraint: Main class for handling of constraints
# PositiveConstraint: handling of constraints where the ship NEEDS to take a certain route (e.g. waterways)
# NegativeConstraint: handling of constraints where the ship MUST NOT pass a certain area (too low water depth,
# too high waves, danger areas...)
# NegativeConstraintFrom weather: negative constraint which needs information from the weather (this includes depth
# information which are stored in the netCDF weather file)
# ConstraintPars: class that initialises ConstraintList
# ConstraintList: list of constraints
#
# constraints implemented so far: LandCrossing (prohibit land crossing), WaterDepth (prohibit crossing of areas with
# too low water depth), StayOnMap (prohibit leaving the area
#           for which the weather data has been obtained
#
# Inclusion in routing algorithm:
#       1) initialise all individual constraints that shall be considered (for example check
#       Isochrones/execute_routing.py)
#       2) initialise ConstraintList object and add all constraints that shall be considered (for example check
#       Isochrones/execute_routing.py)
#       3) during the routing procedure, check for ConstraintList.safe_crossing(lat_start, lat_end, lon_start,
#       lon_end, time) which looks for constraints in
#           between starting point and destination;
#           alternatively it can also be checked for a single point whether a constraint is hit via
#           ConstraintList.safe_endpoint(lat, lon, time)


class Constraint:
    name: str
    message: str
    lat: np.ndarray
    lon: np.ndarray
    time: np.ndarray

    # resource_type: int

    def __init__(self, name):
        self.name = name

    # def get_resource_type(self):
    #    return self.resource_type

    def print_constraint_message(self):
        logger.info(self.message)
        pass

    def constraint_on_point(self, lat, lon, time):
        pass

    def print_debug(self, message):
        logger.debug(self.name + str(": ") + str(message))

    def print_info(self):
        pass

class PositiveConstraint(Constraint):
    def __init__(self, name):
        Constraint.__init__(self, name)

    def get_points(self):
        pass


class PositiveConstraintPoint(PositiveConstraint):
    coord: tuple

    def __init__(self, lat, lon):
        self.coord = (lat, lon)

        super().__init__("OverWaypoint")

    def get_points(self):
        return self.coord

    def print_info(self):
        logger.info(form.get_log_step("intermediate waypoints activated for: " + str(self.coord), 1))


class NegativeContraint(Constraint):
    def __init__(self, name):
        Constraint.__init__(self, name)
        self.message = "At least one point discarded as "


class NegativeConstraintFromWeather(NegativeContraint):
    wt: WeatherCond

    def __init__(self, name, weather):
        NegativeContraint.__init__(self, name)
        self.wt = weather

    def check_weather(self, lat, lon, time):
        pass


class ConstraintPars:
    max_spacing_m: float
    bCheckEndPoints: bool
    bCheckCrossing: bool

    def __init__(self):
        self.max_spacing_m = 125.0
        self.bCheckEndPoints = True
        self.bCheckCrossing = True

    def print(self):
        logger.info("Print settings of Constraint Pars:")
        logger.info(form.get_log_step("max spacing (m)=" + str(self.max_spacing_m), 1))
        logger.info(form.get_log_step("bCheckEndPoints=" + str(self.bCheckEndPoints), 1))


class ConstraintsListFactory:
    def __init__(self):
        pass

    @staticmethod
    def get_constraints_list(constraints_string_list, **kwargs):
        pars = ConstraintPars()
        constraints_list = ConstraintsList(pars)
        is_stay_on_map = False

        if 'land_crossing_global_land_mask' in constraints_string_list:
            land_crossing = LandCrossing()
            constraints_list.add_neg_constraint(land_crossing)

        if 'water_depth' in constraints_string_list:
            if ('data_mode' not in kwargs) or ('min_depth' not in kwargs) or ('depthfile' not in kwargs) or (
                    'map_size' not in kwargs):
                raise ValueError(
                    'To use the depth constraint module, you need to provide the data mode for the download, '
                    'the boat draught, the map size and the path to the depth file.')
            data_mode = kwargs.get('data_mode')
            min_depth = kwargs.get('min_depth')
            map_size = kwargs.get('map_size')
            depthfile = kwargs.get('depthfile')
            water_depth = WaterDepth(data_mode, min_depth, map_size, depthfile)
            constraints_list.add_neg_constraint(water_depth)

        if 'on_map' in constraints_string_list:
            if 'map_size' not in kwargs:
                raise ValueError('To use the on-map constraint module, you need to providethe map size.')
            map_size = kwargs.get('map_size')
            on_map = StayOnMap()
            on_map.set_map(map_size.lat1, map_size.lon1, map_size.lat2, map_size.lon2)
            constraints_list.add_neg_constraint(on_map)
            is_stay_on_map = True

        constraints_list.print_settings()
        return constraints_list


class ConstraintsList:
    pars: ConstraintPars
    positive_constraints: list
    negative_constraints_discrete: list
    negative_constraints_continuous: list
    neg_dis_size: int
    neg_cont_size: int
    pos_size: int

    positive_point_dict: dict
    current_positive: int

    constraints_crossed: list
    weather: WeatherCond

    def __init__(self, pars):
        self.pars = pars
        self.positive_constraints = []
        self.negative_constraints_discrete = []
        self.negative_constraints_continuous = []
        self.constraints_crossed = []
        self.neg_dis_size = 0
        self.neg_cont_size = 0
        self.pos_size = 0

    def print_constraints_crossed(self):
        logger.info("Discarding point as:")
        for iConst in range(0, len(self.constraints_crossed)):
            form.print_step(str(self.constraints_crossed[iConst]), 1)

    def print_settings(self):
        self.pars.print()
        self.print_active_constraints()

    def print_active_constraints(self):
        for Const in self.negative_constraints_continuous:
            Const.print_info()

        for Const in self.negative_constraints_discrete:
            Const.print_info()

        for Const in self.positive_constraints:
            Const.print_info()

    def have_positive(self):
        if self.pos_size > 0:
            return True
        else:
            return False

    def have_negative(self):
        if self.neg_size > 0:
            return True
        else:
            return False

    def init_positive_lists(self, start, finish):
        lat = []
        lon = []
        lat.append(start[0])
        lon.append(start[1])
        for iconst in self.positive_constraints:
            lat.append(iconst.get_points()[0])
            lon.append(iconst.get_points()[1])

        lat.append(finish[0])
        lon.append(finish[1])

        logger.info(form.get_log_step('Tuple of positive constraints:', 0))
        logger.info(form.get_log_step('lat:' + str(lat), 1))
        logger.info(form.get_log_step('lon:' + str(lon), 1))

        self.positive_point_dict = {"lat": lat, "lon": lon}
        self.current_positive = 0

    def reached_positive(self):
        self.current_positive = self.current_positive + 1

    def get_current_destination(self):
        finish_lat = self.positive_point_dict["lat"][self.current_positive + 1]
        finish_lon = self.positive_point_dict["lon"][self.current_positive + 1]
        return (finish_lat, finish_lon)

    def get_current_start(self):
        start_lat = self.positive_point_dict["lat"][self.current_positive]
        start_lon = self.positive_point_dict["lon"][self.current_positive]
        return start_lat, start_lon

    def shall_I_pass(self, lat, lon, time):
        is_constrained = [False for i in range(0, lat.shape[1])]

        if self.pars.bCheckCrossing:
            is_constrained = self.safe_crossing(lat, lon, time)
        elif self.pars.bCheckEndPoints:
            is_constrained = self.safe_endpoint(lat, lon, time, is_constrained)
        if is_constrained.any():
            self.print_constraints_crossed()

    def split_route(self):
        pass

    def safe_endpoint(self, lat, lon, current_time, is_constrained):
        """
        Check whether there is a constraint on the space-time point defined by lat, lon, time. To do so, the code loops
        over all Constraints added to the ConstraintList
        :param lat:
        :param lon:
        :param current_time:
        :param is_constrained:
        :return:
        """
        self.point_failures = {}
        for iConst in range(0, self.neg_dis_size):
            rule = self.negative_constraints_discrete[iConst]
            is_constrained_temp = rule.constraint_on_point(lat, lon, current_time)
            if isinstance(rule, WaterDepth):
                finite = np.isfinite(rule.current_depth)
                self.point_failures["水深缺测"] = ~finite
                self.point_failures[f"水深不足 {rule.min_depth:g} m"] = finite & is_constrained_temp
            else:
                label = {LandCrossing: "陆地", StayOnMap: "地图越界"}.get(type(rule), type(rule).__name__)
                self.point_failures[label] = is_constrained_temp
            if is_constrained_temp.any():
                self.constraints_crossed.append(self.negative_constraints_discrete[iConst].message)
            is_constrained += is_constrained_temp
        return is_constrained

    def safe_crossing(self, lat_start, lon_start, lat_end, lon_end, current_time, is_constrained):
        is_constrained_discrete = is_constrained
        is_constrained_continuous = is_constrained
        is_constrained_discrete = self.safe_crossing_discrete(lat_start, lon_start, lat_end, lon_end, current_time,
                                                              is_constrained)
        is_constrained_continuous = self.safe_crossing_continuous(lat_start, lon_start, lat_end, lon_end,
                                                                  is_constrained)

        # TO BE UPDATED
        is_constrained_array = np.array(is_constrained) | np.array(is_constrained_discrete) \
                                                        | np.array(is_constrained_continuous)
        is_constrained = is_constrained_array.tolist()
        return is_constrained

    def safe_crossing_continuous(self, lat_start, lon_start, lat_end, lon_end, is_constrained):
        is_constrained = np.array(is_constrained)

        logger.debug('Entering continuous checks')
        logger.debug('Length of latitudes: ' + str(len(lat_start)))

        for constr in self.negative_constraints_continuous:
            is_constrained_temp = constr.check_crossing(lat_start, lon_start, lat_end, lon_end)
            is_constrained = np.array(is_constrained) | np.array(is_constrained_temp)

        return is_constrained.tolist()

    def safe_crossing_discrete(self, lat_start, lon_start, lat_end, lon_end, current_time, is_constrained):
        from reliability import sample_legs
        x, y, ids, offsets = sample_legs(lat_start, lon_start, lat_end, lon_end, self.pars.max_spacing_m)
        times = np.asarray(current_time)
        self.samples = (x, y, ids, offsets)
        self.point_failures = {}
        blocked = self.safe_endpoint(y, x, times[ids] if times.ndim else current_time,
                                     np.zeros(len(x), dtype=bool))
        self.failed_legs = {name: int(np.logical_or.reduceat(mask, offsets).sum())
                            for name, mask in self.point_failures.items()}
        failed = np.asarray(is_constrained, bool) | np.logical_or.reduceat(blocked, offsets)
        from reliability import refine_shoals
        for rule in self.negative_constraints_discrete:
            if isinstance(rule, WaterDepth):
                extra = refine_shoals(x, y, ids, failed, rule.current_depth, rule.min_depth, rule._interp)
                failed[extra] = True
                self.failed_legs["浅水区加密复核未通过"] = len(extra)
        from navigation import near_coast
        from environment import land_at
        near=near_coast(y,x)
        i=np.flatnonzero((ids[:-1]==ids[1:]) & (near[:-1]|near[1:]) & ~failed[ids[:-1]])
        if i.size:
            sx,sy,_,off=sample_legs(y[i],x[i],y[i+1],x[i+1],2.5)
            bad=np.unique(ids[i[np.logical_or.reduceat(land_at(sy,sx),off)]])
            failed[bad]=True
            self.failed_legs["岸线加密复核未通过"]=len(bad)
        return failed

    def add_pos_constraint(self, constraint):
        self.positive_constraints.append(constraint)
        self.pos_size += 1

    def add_neg_constraint(self, constraint, option='discrete'):
        if option == 'discrete':
            self.negative_constraints_discrete.append(constraint)
            self.neg_dis_size += 1
            return

        if option == 'continuous':
            self.negative_constraints_continuous.append(constraint)
            self.neg_cont_size += 1
            return

        raise ValueError(
            'You chose to add a negetive constraint with option ' + option + '. However only options -discrete- and '
                                                                             '-continuous- are implemented ')

    def check_weather(self):
        pass


class LandCrossing(NegativeContraint):
    def __init__(self):
        NegativeContraint.__init__(self, "LandCrossing")
        self.message += "crossing land!"  # self.resource_type = 0

    def constraint_on_point(self, lat, lon, time):
        # self.print_debug('checking point: ' + str(lat) + ',' + str(lon))
        return land_at(lat, lon)

    def print_info(self):
        logger.info(form.get_log_step("no land crossing", 1))


class WaterDepth(NegativeContraint):
    map_size: Map
    depth_data: xr  # the xarray.Dataset is expected to have a variable called "z" (as in the original ETOPO dataset)
    current_depth: np.ndarray
    min_depth: float

    def __init__(self, data_mode, min_depth, map_size, depth_path=''):
        NegativeContraint.__init__(self, 'WaterDepth')
        self.message += 'water not deep enough!'
        self.current_depth = np.array([-99])
        self.min_depth = min_depth
        self.map_size = map_size

        self.depth_data = None

        if data_mode != 'from_file':
            raise ValueError('Only local depth files are supported')
        self.depth_data = xr.open_dataset(depth_path)

    def set_draught(self, depth):
        self.min_depth = depth

    def constraint_on_point(self, lat, lon, time):
        self.check_depth(lat, lon, time)
        return_value = ~np.isfinite(self.current_depth) | (self.current_depth > -self.min_depth)
        # form.print_step('current_depth:' + str(self.current_depth), 1)
        return return_value

    def check_depth(self, lat, lon, time):
        from scipy.interpolate import RegularGridInterpolator
        if not hasattr(self, '_interp'):
            self._interp = RegularGridInterpolator((self.depth_data.latitude.values,self.depth_data.longitude.values),
                                                   self.depth_data.z.values,bounds_error=False,fill_value=np.nan)
        self.current_depth = self._interp((np.asarray(lat),np.asarray(lon)))

    def print_info(self):
        logger.info(form.get_log_step("minimum water depth=" + str(self.min_depth) + "m", 1))

    def get_current_depth(self, lat, lon):
        self.check_depth(lat, lon, None)
        return self.current_depth

class StayOnMap(NegativeContraint):
    lat1: float
    lon1: float
    lat2: float
    lon2: float

    def __init__(self):
        NegativeContraint.__init__(self, "StayOnMap")
        self.message += "leaving wheather map!"  # self.resource_type = 0

    def constraint_on_point(self, lat, lon, time):
        # self.print_debug('checking point: ' + str(lat) + ',' + str(lon))
        is_on_map = ((lat > self.lat2) + (lat < self.lat1) + (lon > self.lon2) + (lon < self.lon1))
        return is_on_map

    def print_info(self):
        logger.info(form.get_log_step("stay on wheather map", 1))

    def set_map(self, lat1, lon1, lat2, lon2):
        self.lat1 = lat1
        self.lon1 = lon1
        self.lat2 = lat2
        self.lon2 = lon2


