import logging
from pathlib import Path
from frontier import Guidance, winners, trace
from datetime import timedelta

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from geovectorslib import geod
from scipy.stats import binned_statistic
from astropy import units as u

import WeatherRoutingTool.utils.formatting as form
import WeatherRoutingTool.utils.unit_conversion as units
from WeatherRoutingTool.algorithms.routingalg import RoutingAlg
from WeatherRoutingTool.constraints.constraints import *
from WeatherRoutingTool.routeparams import RouteParams
from WeatherRoutingTool.ship.ship import Boat
from WeatherRoutingTool.ship.shipparams import ShipParams
from WeatherRoutingTool.weather import WeatherCond

logger = logging.getLogger('WRT.Isobased')


class IsoBased(RoutingAlg):
    """
    All variables that are named *_per_step constitute (M,N) arrays, whereby N corresponds to the number of
    courses (plus 1) and M corresponds to the number of routing steps.
    At the start of each routing step 'count', the element(s) at the position 'count' of the following arrays
    correspond to properties of the point of departure of the respective routing step. This means that
    for 'count = 0' the elements of lats_per_step and lons_per_step correspond to the coordinates of the
    departure point of the whole route. The first elements of the attributes
     - course_per_step
     - dist_per_step
     - speed_per_step
    are 0 to satisfy this definition.
    """
    ncount: int  # total number of routing steps
    count: int  # current routing step

    route_reached_destination: bool  # True everytime one route (or more) reaches the destination in a routing step
    route_reached_waypoint: bool

    start_temp: tuple  # changes if intermediate waypoints are used
    finish_temp: tuple  # changes if intermediate waypoints are used
    gcr_course_temp: tuple

    lats_per_step: np.ndarray  # lats: (M,N) array, N=headings+1, M=steps (M decreasing)
    lons_per_step: np.ndarray  # longs: (M,N) array, N=headings+1, M=steps
    course_per_step: np.ndarray  # course (0 - 360°)
    dist_per_step: np.ndarray  # geodesic distance traveled per time stamp:
    shipparams_per_step: ShipParams  # object storing ship parameters (fuel rate, power consumption ...)
    starttime_per_step: np.ndarray  # start time for every routing step (datetime object)
    absolutefuel_per_step: np.ndarray   # (kg)

    current_course: np.ndarray  # current course (0-360°)

    # the lenght of the following arrays depends on the number of courses (course segments)
    full_dist_traveled: np.ndarray  # full geodesic distance since start for all courses
    full_time_traveled: np.ndarray  # time elapsed since start for all courses
    time: np.ndarray  # current datetime for all courses

    course_segments: int  # number of course segments in the range of -180° to 180°
    course_increments_deg: int  # increment between different variants
    prune_sector_deg_half: int  # angular range of course that is considered for pruning (only one half, 0-180°)
    prune_segments: int  # number of course bins that are used for pruning
    prune_symmetry_axis: str  # method to define pruning symmetry axis
    prune_groups: str   # method to define grouping of route segments before the pruning
    minimisation_criterion: str  # minimisation criterion

    desired_number_of_routes: int
    current_number_of_routes: int
    current_step_routes: pd.DataFrame
    next_step_routes: pd.DataFrame
    route_list: list
    pruning_error: bool

    def __init__(self, config):
        super().__init__(config)

        self.guide = Guidance(config, self.finish)
        self.trace_path = Path(config.ROUTE_PATH)/'search.jsonl'
        self.ncount = config.ISOCHRONE_MAX_ROUTING_STEPS
        self.count = 0

        self.lats_per_step = np.array([[self.start[0]]])
        self.lons_per_step = np.array([[self.start[1]]])
        self.course_per_step = np.array([[0]]) * u.degree
        self.dist_per_step = np.array([[0]]) * u.meter
        self.shipparams_per_step = ShipParams.set_default_array()
        self.starttime_per_step = np.array([[self.departure_time]])
        self.absolutefuel_per_step = np.array([[0]]) * u.kg

        self.time = np.array([self.departure_time])
        self.full_time_traveled = np.array([0]) * u.s
        self.full_dist_traveled = np.array([0]) * u.m

        self.route_reached_destination = False
        self.route_reached_waypoint = False
        self.pruning_error = False

        self.finish_temp = self.finish
        self.start_temp = self.start
        self.gcr_course_temp = self.gcr_course

        self.desired_number_of_routes = config.ISOCHRONE_NUMBER_OF_ROUTES
        self.current_number_of_routes = 0
        self.current_step_routes = pd.DataFrame()
        self.next_step_routes = pd.DataFrame()
        self.route_list = []

        self.minimisation_criterion = 'squareddist_over_disttodest'

        self.set_pruning_settings(sector_deg_half=config.ISOCHRONE_PRUNE_SECTOR_DEG_HALF,
                                  seg=config.ISOCHRONE_PRUNE_SEGMENTS, prune_groups=config.ISOCHRONE_PRUNE_GROUPS,
                                  prune_symmetry_axis=config.ISOCHRONE_PRUNE_SYMMETRY_AXIS)
        self.set_course_segments(config.ROUTER_HDGS_SEGMENTS, config.ROUTER_HDGS_INCREMENTS_DEG)
        self.set_minimisation_criterion(config.ISOCHRONE_MINIMISATION_CRITERION)

        self.path_to_route_folder = config.ROUTE_PATH

    def print_init(self):
        RoutingAlg.print_init(self)
        logger.info(form.get_log_step('pruning settings', 1))
        logger.info(form.get_log_step('ISOCHRONE_PRUNE_SECTOR_DEG_HALF: ' + str(self.prune_sector_deg_half), 2))
        logger.info(form.get_log_step('ISOCHRONE_PRUNE_SEGMENTS: ' + str(self.prune_segments), 2))
        logger.info(form.get_log_step('ISOCHRONE_PRUNE_SYMMETRY_AXIS: ' + str(self.prune_symmetry_axis), 2))
        logger.info(form.get_log_step('ISOCHRONE_PRUNE_GROUPS: ' + str(self.prune_groups), 2))
        logger.info(form.get_log_step('ISOCHRONE_MINIMISATION_CRITERION: ' + str(self.minimisation_criterion), 2))
        logger.info(form.get_log_step('ROUTER_HDGS_SEGMENTS: ' + str(self.course_segments), 2))
        logger.info(form.get_log_step('ROUTER_HDGS_INCREMENTS_DEG: ' + str(self.course_increments_deg), 2))

    def print_current_status(self):
        logger.info('PRINTING ALG SETTINGS')
        logger.info('step = ', self.count)
        logger.info('start', self.start)
        logger.info('finish', self.finish)
        logger.info('per-step variables:')
        logger.info(form.get_log_step('lats_per_step = ' + str(self.lats_per_step)))
        logger.info(form.get_log_step('lons_per_step = ' + str(self.lons_per_step)))
        logger.info(form.get_log_step('courses = ' + str(self.course_per_step)))
        logger.info(form.get_log_step('dist_per_step = ' + str(self.dist_per_step)))
        logger.info(form.get_log_step('starttime_per_step = ' + str(self.starttime_per_step)))
        logger.info(form.get_log_step('absolut_fuel_per_step = ' + str(self.absolutefuel_per_step)))

        self.shipparams_per_step.print()

        logger.info('per-course variables')
        logger.info(form.get_log_step('time =' + str(self.time)))
        logger.info(form.get_log_step('full_dist_traveled=' + str(self.full_dist_traveled)))
        logger.info(form.get_log_step('full_time_traveled = ' + str(self.full_time_traveled)))

    def print_shape(self):
        logger.info('PRINTING SHAPE')
        logger.info('per-step variables:')
        logger.info(form.get_log_step('lats_per_step = ' + str(self.lats_per_step.shape)))
        logger.info(form.get_log_step('lons_per_step = ' + str(self.lons_per_step.shape)))
        logger.info(form.get_log_step('courses = ' + str(self.course_per_step.shape)))
        logger.info(form.get_log_step('dist_per_step = ' + str(self.dist_per_step.shape)))
        logger.info(form.get_log_step('absolute_fuel_per_step = ' + str(self.absolutefuel_per_step.shape)))

        self.shipparams_per_step.print_shape()

        logger.info('per-course variables:')
        logger.info(form.get_log_step('time =' + str(self.time.shape)))
        logger.info(form.get_log_step('full_dist_traveled = ' + str(self.full_dist_traveled.shape)))
        logger.info(form.get_log_step('full_time_traveled = ' + str(self.full_time_traveled.shape)))

    def current_position(self):
        logger.info('CURRENT POSITION')
        logger.info('lats = ', self.current_lats)
        logger.info('lons = ', self.current_lons)
        logger.info('course = ', self.current_course)
        logger.info('full_time_traveled = ', self.full_time_traveled)

    def define_courses(self):
        # branch out for multiple headings
        nof_input_routes = self.lats_per_step.shape[1]

        new_finish_one = np.repeat(self.finish_temp[0], nof_input_routes)
        new_finish_two = np.repeat(self.finish_temp[1], nof_input_routes)

        new_course = geod.inverse(self.lats_per_step[0], self.lons_per_step[0], new_finish_one, new_finish_two)

        self.lats_per_step = np.repeat(self.lats_per_step, self.course_segments + 1, axis=1)
        self.lons_per_step = np.repeat(self.lons_per_step, self.course_segments + 1, axis=1)
        self.dist_per_step = np.repeat(self.dist_per_step, self.course_segments + 1, axis=1)
        self.course_per_step = np.repeat(self.course_per_step, self.course_segments + 1, axis=1)
        self.starttime_per_step = np.repeat(self.starttime_per_step, self.course_segments + 1, axis=1)
        self.absolutefuel_per_step = np.repeat(self.absolutefuel_per_step, self.course_segments + 1, axis=1)

        self.shipparams_per_step.define_courses(self.course_segments)

        self.full_time_traveled = np.repeat(self.full_time_traveled, self.course_segments + 1, axis=0)
        self.full_dist_traveled = np.repeat(self.full_dist_traveled, self.course_segments + 1, axis=0)
        self.time = np.repeat(self.time, self.course_segments + 1, axis=0)
        self.check_course_def()

        # determine new headings - centered around gcrs X0 -> X_prev_step
        delta_hdgs = np.linspace(-self.course_segments / 2 * self.course_increments_deg,
                                 +self.course_segments / 2 * self.course_increments_deg, self.course_segments + 1)
        # Reserve the outermost pair for a temporary move away from a blocked goal.
        if self.course_segments >= 10:
            delta_hdgs[0],delta_hdgs[-1] = 120*u.deg,-120*u.deg
        delta_hdgs = np.tile(delta_hdgs, nof_input_routes)

        self.current_course = new_course['azi1'] * u.degree  # center courses around gcr
        self.current_course = np.repeat(self.current_course, self.course_segments + 1)
        self.current_course = self.current_course - delta_hdgs
        self.current_course = units.cut_angles(self.current_course)

    def define_initial_variants(self):
        pass

    def execute_routing(self, boat: Boat, wt: WeatherCond, constraints_list: ConstraintsList, verbose=False):
        """
        Progress one isochrone with pruning/optimising route for specific time segment

            Parameters:
                iso1 (Isochrone) - starting isochrone
                start_point (tuple) - starting point of the route
                end_point (tuple) - end point of the route
                x1_coords (tuple) - tuple of arrays (lats, lons)
                x2_coords (tuple) - tuple of arrays (lats, lons)
                boat (dict) - boat profile
                winds (dict) - wind functions
                start_time (datetime) - start time
                delta_time (float) - time to move in seconds
                params (dict) - isochrone calculation parameters

            Returns:
                iso (Isochrone) - next isochrone
        """
        self.check_settings()
        self.check_for_positive_constraints(constraints_list)
        self.define_initial_variants()
        # start_time=time.time()
        # self.print_shape()

        # Note: self.count starts at 0
        while self.count < self.ncount:
            logger.info(form.get_line_string())
            logger.info('Step ' + str(self.count))

            self.define_courses_per_step()
            self.move_boat_direct(wt, boat, constraints_list)

            # Distinguish situations where the ship reached the final destination and where it reached a waypoint
            if self.route_reached_destination:
                logger.info('Initiating last step at routing step ' + str(self.count))

                break

            self.pruning_per_step(True)

            if self.pruning_error:
                break
            else:
                self.count += 1

        if not self.route_reached_destination:
            if self.pruning_error:
                raise RuntimeError(f"第 {self.count+1} 步剪枝后没有可保留的方向。请调整燃油步长或航点。")
            nearest = getattr(self,'best_km',float('inf'))
            raise RuntimeError(f"搜索中最近保留位置距终点 {nearest:.2f} km。已用完 {self.ncount} 步仍未到达终点。每步 {self.delta_fuel.value:g} kg，"
                               f"累计燃油预算 {self.ncount*self.delta_fuel.value:g} kg。"
                               "可增加最大搜索步数，或调整每步燃油预算后重试。")
        self.final_pruning()
        return self.terminate()

    def move_boat_direct(self, wt: WeatherCond, boat: Boat, constraint_list: ConstraintsList):
        """
        calculate new boat position for current time step based on wind and boat function
        """
        from reliability import EARTH, valid_performance
        from datetime import timedelta
        lat, lon = self.get_current_lats(), self.get_current_lons()
        speed = boat.get_boat_speed().to_value(u.m/u.s)
        # Each parent has a dedicated straight-to-goal variant. Price it on
        # its true bearing BEFORE deciding whether this step can finish.
        direct = np.arange(len(lat)) % (self.course_segments+1) == self.course_segments//2
        az, _, remaining = EARTH.inv(lon, lat, np.full(len(lat), self.finish[1]),
                                     np.full(len(lat), self.finish[0]))
        self.current_course[direct] = (az[direct] % 360)*u.deg
        params = boat.get_ship_parameters(self.current_course, lat, lon, self.time, None, True)
        from integration import advance
        seconds,reached,good=advance(boat,params,lat,lon,self.time,self.current_course.to_value(u.deg),
                                     direct,remaining,self.delta_fuel.to_value(u.kg))
        dist = seconds*speed
        x, y, _ = EARTH.fwd(lon, lat, self.current_course.to_value(u.deg), dist)
        x[reached], y[reached] = self.finish[1], self.finish[0]
        move = dict(lat2=y, lon2=x)
        end_time = [t+timedelta(seconds=float(sec)) for t,sec in zip(self.time,seconds)]
        weather_ok = boat.weather_at(y, x, end_time, mask=True)
        blocked = ~good | ~weather_ok
        blocked |= self.check_constraints(move, constraint_list)
        grid=boat.weather_grid()
        begin=np.asarray(self.time, dtype="datetime64[ns]")
        end=np.asarray(end_time,dtype="datetime64[ns]")
        expired=end>grid.time.values.max()
        # When the fixed data cube has gaps, check intermediate 10 m wind
        # on the same geodesic samples as the other constraints.
        from environment import coverage, WIND
        if not hasattr(self, 'full_wind'):
            self.full_wind=all(np.isfinite(grid[k].values).all() for k in WIND)
        if not self.full_wind:
            sx,sy,ids,offsets=constraint_list.samples
            n=np.diff(np.r_[offsets,len(sx)])-1
            ratio=(np.arange(len(ids))-offsets[ids])/n[ids]
            t=begin[ids]+(end-begin)[ids]*ratio
            invalid=~coverage(grid,sy,sx,t)[0]
            weather_ok &= ~np.logical_or.reduceat(invalid,offsets)
            blocked |= ~weather_ok
        self.blocked = blocked
        self.positions=(x,y)
        self.remaining_km=EARTH.inv(x,y,np.full(len(x),float(self.finish[1])),
                                     np.full(len(y),float(self.finish[0])))[2]/1000
        unreachable=(grid.time.values[-1]-end)/np.timedelta64(1,'s')+1e-5 < self.remaining_km*1000/speed
        too_late=unreachable & ~blocked
        blocked |= unreachable
        from navigation import check_arrivals
        rejected=check_arrivals(self,np.flatnonzero(reached & ~blocked),x,y,boat,end,grid)
        blocked[rejected]=True
        self.bool_arr_reached_final = reached & ~blocked
        self.route_reached_destination = bool(self.bool_arr_reached_final.any())
        reasons = {"剩余时段无法抵达":int(too_late.sum()),"终选全程复核失败":len(rejected),"功率、积分、气象或航时无效": int((~good).sum()),
                   "超出气象结束时间": int(expired.sum()),
                   "必要风场缺测或空间越界": int((~weather_ok & ~expired).sum()),
                   **constraint_list.failed_legs}
        self.rejections=reasons
        if self.route_reached_destination or blocked.all():
            trace(self,np.flatnonzero(self.bool_arr_reached_final).tolist())
        if blocked.all():
            counts = "，".join(f"{key} {n} 条" for key,n in reasons.items() if n)
            hint = ("请提前出发或缩短航程。" if (expired|unreachable).all() else
                    "请核对船速、功率、积分节点风场及剩余气象时长。" if not good.any() else
                    "请检查航点附近的陆地、水深与气象覆盖，或调整燃油步长。")
            raise RuntimeError(f"第 {self.count+1} 步全部 {len(lat)} 条候选航段被排除。"
                               f"各原因可重叠，{counts}。{hint}")
        self.update_position(move, blocked, dist*u.m)
        self.update_time(seconds*u.s)
        self.update_fuel(seconds*u.s*params.fuel_rate, params.fuel_rate)
        self.update_shipparams(params)

    def update_shipparams(self, ship_params_single_step):
        new_rpm = np.vstack((ship_params_single_step.get_rpm(), self.shipparams_per_step.get_rpm()))
        new_power = np.vstack((ship_params_single_step.get_power(), self.shipparams_per_step.get_power()))
        new_speed = np.vstack((ship_params_single_step.get_speed(), self.shipparams_per_step.get_speed()))
        new_rwind = np.vstack((ship_params_single_step.get_rwind(), self.shipparams_per_step.get_rwind()))
        new_rcalm = np.vstack((ship_params_single_step.get_rcalm(), self.shipparams_per_step.get_rcalm()))
        new_rwaves = np.vstack((ship_params_single_step.get_rwaves(), self.shipparams_per_step.get_rwaves()))
        new_rshallow = np.vstack((ship_params_single_step.get_rshallow(), self.shipparams_per_step.get_rshallow()))
        new_rroughness = np.vstack(
            (ship_params_single_step.get_rroughness(), self.shipparams_per_step.get_rroughness()))
        new_wave_height = np.vstack((ship_params_single_step.get_wave_height(),
                                     self.shipparams_per_step.get_wave_height()))
        new_wave_direction = np.vstack((ship_params_single_step.get_wave_direction(),
                                        self.shipparams_per_step.get_wave_direction()))
        new_wave_period = np.vstack((ship_params_single_step.get_wave_period(),
                                     self.shipparams_per_step.get_wave_period()))
        new_u_currents = np.vstack((ship_params_single_step.get_u_currents(),
                                    self.shipparams_per_step.get_u_currents()))
        new_v_currents = np.vstack((ship_params_single_step.get_v_currents(),
                                    self.shipparams_per_step.get_v_currents()))
        new_u_wind_speed = np.vstack((ship_params_single_step.get_u_wind_speed(),
                                      self.shipparams_per_step.get_u_wind_speed()))
        new_v_wind_speed = np.vstack((ship_params_single_step.get_v_wind_speed(),
                                      self.shipparams_per_step.get_v_wind_speed()))
        new_pressure = np.vstack((ship_params_single_step.get_pressure(), self.shipparams_per_step.get_pressure()))
        new_air_temperature = np.vstack((ship_params_single_step.get_air_temperature(),
                                         self.shipparams_per_step.get_air_temperature()))
        new_salinity = np.vstack((ship_params_single_step.get_salinity(),
                                  self.shipparams_per_step.get_salinity()))
        new_water_temperature = np.vstack((ship_params_single_step.get_water_temperature(),
                                           self.shipparams_per_step.get_water_temperature()))
        new_status = np.vstack((ship_params_single_step.get_status(), self.shipparams_per_step.get_status()))
        new_message = np.vstack((ship_params_single_step.get_message(), self.shipparams_per_step.get_message()))

        self.shipparams_per_step.set_rpm(new_rpm)
        self.shipparams_per_step.set_power(new_power)
        self.shipparams_per_step.set_speed(new_speed)
        self.shipparams_per_step.set_rwind(new_rwind)
        self.shipparams_per_step.set_rcalm(new_rcalm)
        self.shipparams_per_step.set_rwaves(new_rwaves)
        self.shipparams_per_step.set_rshallow(new_rshallow)
        self.shipparams_per_step.set_rroughness(new_rroughness)
        self.shipparams_per_step.set_wave_height(new_wave_height)
        self.shipparams_per_step.set_wave_direction(new_wave_direction)
        self.shipparams_per_step.set_wave_period(new_wave_period)
        self.shipparams_per_step.set_u_currents(new_u_currents)
        self.shipparams_per_step.set_v_currents(new_v_currents)
        self.shipparams_per_step.set_u_wind_speed(new_u_wind_speed)
        self.shipparams_per_step.set_v_wind_speed(new_v_wind_speed)
        self.shipparams_per_step.set_pressure(new_pressure)
        self.shipparams_per_step.set_air_temperature(new_air_temperature)
        self.shipparams_per_step.set_salinity(new_salinity)
        self.shipparams_per_step.set_water_temperature(new_water_temperature)
        self.shipparams_per_step.set_status(new_status)
        self.shipparams_per_step.set_message(new_message)

    def check_course_def(self):
        if (not ((self.lats_per_step.shape[1] == self.lons_per_step.shape[1]) and (
                self.lats_per_step.shape[1] == self.course_per_step.shape[1]) and (
                         self.lats_per_step.shape[1] == self.dist_per_step.shape[1]))):
            raise 'define_courses: number of columns not matching!'

        if (not ((self.lats_per_step.shape[0] == self.lons_per_step.shape[0]) and (
                self.lats_per_step.shape[0] == self.course_per_step.shape[0]) and (
                         self.lats_per_step.shape[0] == self.dist_per_step.shape[0]) and (
                         self.lats_per_step.shape[0] == (self.count + 1)))):
            raise ValueError(
                'define_courses: number of rows not matching! count = ' + str(self.count) + ' lats per step ' + str(
                    self.lats_per_step.shape[0]))

    def get_pruned_indices_statistics(self, bin_stat, bin_edges, bin_number, trim):
        return winners(self.full_dist_traveled,bin_number,bin_edges,self.blocked,trim)

    def pruning(self, trim, bins):
        debug = False
        valid_pruning_segments = -99

        # ToDo: use logger.debug and args.debug

        is_pruned = False
        if self.prune_groups == 'larger_direction':
            logger.info('Executing larger-direction-based pruning.')
            bin_stat, bin_edges, bin_number = self.larger_direction_based_pruning(bins)
            idxs = self.get_pruned_indices_statistics(bin_stat, bin_edges, bin_number, trim)
            is_pruned = True
        if self.prune_groups == 'courses':
            logger.info('Executing courses-based pruning.')
            bin_stat, bin_edges, bin_number = self.courses_based_pruning(bins)
            idxs = self.get_pruned_indices_statistics(bin_stat, bin_edges, bin_number, trim)
            is_pruned = True
        if self.prune_groups == 'branch':
            logger.info('Executing branch-based pruning.')
            idxs = self.branch_based_pruning()
            is_pruned = True

        if not is_pruned:
            raise ValueError('The selected pruning option is not available!')

        # ToDo: use logger.debug and args.debug

        idxs = [i for i in idxs if not self.blocked[i]]
        valid_pruning_segments = len(idxs)
        idxs = self.guide.augment(idxs,self.lats_per_step[0],self.lons_per_step[0],self.blocked)
        trace(self,idxs,valid_pruning_segments)
        if not idxs:
            logger.error(' All pruning segments fully constrained for step ' + str(self.count) + '!')
            self.pruning_error = True
            return
        elif (valid_pruning_segments < self.prune_segments * 0.1):
            logger.warning(' More than 90% of primary direction bins empty for step ' + str(self.count) + '!')
        elif (valid_pruning_segments < self.prune_segments * 0.5):
            logger.warning(' More than 50% of primary direction bins empty for step ' + str(self.count) + '!')

        # Return a trimmed isochrone
        try:
            self.lats_per_step = self.lats_per_step[:, idxs]
            self.lons_per_step = self.lons_per_step[:, idxs]
            self.course_per_step = self.course_per_step[:, idxs]
            self.dist_per_step = self.dist_per_step[:, idxs]
            self.absolutefuel_per_step = self.absolutefuel_per_step[:, idxs]
            self.shipparams_per_step.select(idxs)

            self.starttime_per_step = self.starttime_per_step[:, idxs]

            self.current_course = self.current_course[idxs]
            self.full_dist_traveled = self.full_dist_traveled[idxs]
            self.full_time_traveled = self.full_time_traveled[idxs]
            self.time = self.time[idxs]
        except IndexError:
            raise Exception('Pruned indices running out of bounds.')

    def courses_based_pruning(self, bins):
        bin_stat, bin_edges, bin_number = binned_statistic(self.current_course, self.full_dist_traveled,
                                                           statistic=np.nanmax, bins=bins)
        return bin_stat, bin_edges, bin_number

    def larger_direction_based_pruning(self, bins):
        start_lats = np.repeat(self.start_temp[0], self.lats_per_step.shape[1])
        start_lons = np.repeat(self.start_temp[1], self.lons_per_step.shape[1])
        larger_direction = geod.inverse(start_lats, start_lons, self.lats_per_step[0], self.lons_per_step[0])
        larger_direction = (larger_direction['azi1']-self.bin_center+180)%360-180
        bin_stat, bin_edges, bin_number = binned_statistic(larger_direction, self.full_dist_traveled,
                                                           statistic=np.nanmax, bins=bins)
        return bin_stat, bin_edges, bin_number

    def branch_based_pruning(self):
        df_current_last_step = pd.DataFrame()
        df_current_last_step['st_lat'] = self.lats_per_step[1, :]
        df_current_last_step['st_lon'] = self.lons_per_step[1, :]
        df_current_last_step['dist'] = self.full_dist_traveled

        len_df = df_current_last_step.shape[0]

        df_current_last_step.set_index(pd.RangeIndex(start=0, stop=len_df), inplace=True)
        df_current_last_step.rename_axis('st_index', inplace=True)
        df_current_last_step = df_current_last_step.reset_index()
        df_current_last_step.set_index(['st_lat', 'st_lon'], inplace=True, drop=False)
        df_grouped_by_routes_has_same_origin = df_current_last_step.groupby(level=['st_lat', 'st_lon'])

        unique_origins = df_grouped_by_routes_has_same_origin.groups.keys()
        idxs = []

        for unique_key in unique_origins:
            specific_route_group = df_grouped_by_routes_has_same_origin.get_group(unique_key)

            max_dist = specific_route_group['dist'].max()
            if max_dist == 0.:
                continue

            max_dist_indxs = specific_route_group[specific_route_group['dist'] == max_dist]['st_index']
            max_dist_indxs = max_dist_indxs.values
            max_dist_indxs = max_dist_indxs.astype('int32')

            idxs.append(max_dist_indxs[0])
        return idxs

    def pruning_per_step(self, trim=True):
        if self.prune_symmetry_axis == 'gcr':
            self.pruning_gcr_centered(trim)
        else:
            self.pruning_headings_centered(trim)

    def pruning_gcr_centered(self, trim=True):
        '''
        For every pruning segment, select the route that maximises the distance towards the starting point (or last
        intermediate waypoint). All other routes are discarded. The symmetry axis of the pruning segments is defined
        based on the gcr
        of the current 'mean' position towards the (temporary) destination.
        '''
        # ToDo: use logger.debug and args.debug
        debug = False

        # Calculate the auxiliary coordinate for the definition of pruning symmetry axis. The route is propagated
        # towards the coordinate
        # which is reached if one travels from the starting point (or last intermediate waypoint) in the direction
        # of the course defined by the distance between the start point and the destination for the mean distance
        # travelled
        # during the current routing step.
        start_lats = np.repeat(self.start_temp[0], self.lats_per_step.shape[1])
        start_lons = np.repeat(self.start_temp[1], self.lons_per_step.shape[1])
        full_travel_dist = geod.inverse(start_lats, start_lons, self.lats_per_step[0], self.lons_per_step[0])
        mean_dist = np.mean(full_travel_dist['s12'])
        gcr_point = geod.direct([self.start_temp[0]], [self.start_temp[1]], self.gcr_course_temp.value, mean_dist)

        new_course = geod.inverse(gcr_point['lat2'], gcr_point['lon2'], [self.finish_temp[0]], [self.finish_temp[1]])
        new_course['azi1'] = new_course['azi1'] * u.degree

        # ToDo: use logger.debug and args.debug

        # define pruning area
        azi0s = np.repeat(new_course['azi1'], self.prune_segments + 1)

        delta_hdgs = np.linspace(-self.prune_sector_deg_half, +self.prune_sector_deg_half, self.prune_segments + 1)

        if self.prune_groups == 'larger_direction':
            self.bin_center=float(new_course['azi1'].to_value(u.deg)[0])
            bins=delta_hdgs.to_value(u.deg)
        else:
            bins=np.sort(units.cut_angles(azi0s - delta_hdgs))

        self.pruning(trim, bins)

    def pruning_headings_centered(self, trim=True):
        '''
        For every pruning segment, select the route that maximises the distance towards the starting point (or last
        intermediate waypoint). All other routes are discarded. The symmetry axis of the pruning segments is given by
        the median of all considered courses.
        '''
        # ToDo: use logger.debug and args.debug
        debug = False

        # propagate current end points towards temporary destination
        non_zero_idxs = np.where(self.full_dist_traveled != 0)[0]
        cat_lats = self.lats_per_step[0][non_zero_idxs]
        cat_lons = self.lons_per_step[0][non_zero_idxs]
        new_finish_one = np.repeat(self.finish_temp[0], cat_lats.shape[0])
        new_finish_two = np.repeat(self.finish_temp[1], cat_lats.shape[0])

        new_course = geod.inverse(cat_lats, cat_lons, new_finish_one, new_finish_two)
        mean_course = np.median(new_course['azi1']) * u.degree


        # define pruning area
        bins = units.get_angle_bins(mean_course - self.prune_sector_deg_half,
                                    mean_course + self.prune_sector_deg_half, self.prune_segments + 1)

        bins = np.sort(bins)

        # ToDo: use logger.debug and args.debug

        self.pruning(trim, bins)

    def define_courses_per_step(self):
        self.define_courses()

    def set_pruning_settings(self, sector_deg_half, seg, prune_groups, prune_symmetry_axis='gcr'):
        self.prune_sector_deg_half = sector_deg_half * u.degree
        self.prune_segments = seg
        self.prune_groups = prune_groups
        self.prune_symmetry_axis = prune_symmetry_axis

    def set_minimisation_criterion(self, min_str):
        self.minimisation_criterion = min_str

    def set_course_segments(self, seg, inc):
        self.course_segments = seg
        self.course_increments_deg = inc * u.degree

    def get_current_course(self):
        return self.current_course

    def get_current_lats(self):
        return self.lats_per_step[0, :]

    def get_current_lons(self):
        return self.lons_per_step[0, :]

    def get_current_speed(self):
        return self.speed_per_step[0]

    def check_settings(self):
        if (self.course_segments / 2 * self.course_increments_deg >= self.prune_sector_deg_half):
            raise ValueError(
                'Prune sector does not contain all courses. Please adjust settings. (course_segments=' + str(
                    self.course_segments) + ', course_increments_deg=' + str(
                    self.course_increments_deg) + ', prune_sector_deg_half=' + str(self.prune_sector_deg_half))
        if ((self.course_segments % 2) != 0):
            raise ValueError(
                'Please provide an even number of course segments, you chose: ' + str(self.course_segments))

        if ((self.prune_segments % 2) != 0):
            raise ValueError('Please provide an even number of prune segments, you chose: ' + str(self.prune_segments))

    def get_final_index(self):
        idx = np.argmax(self.full_dist_traveled)
        return idx

    def terminate(self, **kwargs):
        super().terminate()
        logger.info('DirectPowerBoat 逐航段校验将由独立验收完成。')

        self.lats_per_step = np.flip(self.lats_per_step, 0)
        self.lons_per_step = np.flip(self.lons_per_step, 0)
        self.course_per_step = np.flip(self.course_per_step, 0)
        self.dist_per_step = np.flip(self.dist_per_step, 0)
        self.starttime_per_step = np.flip(self.starttime_per_step, 0)
        self.shipparams_per_step.flip()

        # Remove initial bookkeeping row and ShipParams.flip's wire sentinel.
        self.course_per_step = self.course_per_step[1:]
        self.dist_per_step = self.dist_per_step[1:]
        for key, values in vars(self.shipparams_per_step).items():
            if isinstance(values, np.ndarray) and values.ndim and len(values) == len(self.lats_per_step):
                setattr(self.shipparams_per_step, key, values[:-1])
        route = RouteParams(count=len(self.lats_per_step)-1, start=self.start, finish=self.finish, gcr=self.full_dist_traveled,
                            route_type='min_time_route',
                            time=self.full_time_traveled,
                            lats_per_step=self.lats_per_step[:],
                            lons_per_step=self.lons_per_step[:],
                            course_per_step=self.course_per_step[:],
                            dists_per_step=self.dist_per_step[:],
                            starttime_per_step=self.starttime_per_step[:],
                            ship_params_per_step=self.shipparams_per_step
                            )

        return route

    def check_constraints(self, move, constraint_list):
        debug = False

        is_constrained = [False for i in range(0, self.lats_per_step.shape[1])]
        is_constrained = constraint_list.safe_crossing(self.lats_per_step[0], self.lons_per_step[0], move['lat2'],
                                                       move['lon2'], self.time, is_constrained)
        return is_constrained

    def update_position(self, move, is_constrained, dist):
        debug = False
        self.lats_per_step = np.vstack((move['lat2'], self.lats_per_step))
        self.lons_per_step = np.vstack((move['lon2'], self.lons_per_step))
        self.dist_per_step = np.vstack((dist, self.dist_per_step))
        self.course_per_step = np.vstack((self.current_course, self.course_per_step))

        # ToDo: use logger.debug and args.debug

        start_lats = np.repeat(self.start_temp[0], self.lats_per_step.shape[1])
        start_lons = np.repeat(self.start_temp[1], self.lons_per_step.shape[1])
        travel_dist = geod.inverse(start_lats, start_lons, move['lat2'], move['lon2'])  # calculate full distance
        end_lats = np.repeat(self.finish_temp[0], self.lats_per_step.shape[1])
        end_lons = np.repeat(self.finish_temp[1], self.lons_per_step.shape[1])
        dist_to_dest = geod.inverse(move['lat2'], move['lon2'], end_lats, end_lons)  # calculate full distance

        # traveled, azimuth of gcr connecting start and new position
        # self.current_variant = gcrs['azi1']
        # self.current_azimuth = gcrs['azi1']
        # gcrs['s12'][is_constrained] = 0
        travel_dist['s12'][is_constrained] = 0

        concatenated_distance = np.sum(self.dist_per_step, axis=0)
        concatenated_distance[is_constrained] = 0

        if np.all(dist_to_dest['s12']) > 0:
            if self.minimisation_criterion == 'squareddist_over_disttodest':
                self.full_dist_traveled = travel_dist['s12'] * travel_dist['s12'] / dist_to_dest['s12']
            if self.minimisation_criterion == 'dist':
                self.full_dist_traveled = travel_dist['s12']
        else:
            self.full_dist_traveled = travel_dist['s12']
        # ToDo: use logger.debug and args.debug

    def update_fuel(self, delta_fuel, fuel_rate):
        self.shipparams_per_step.set_fuel_rate(np.vstack((fuel_rate, self.shipparams_per_step.get_fuel_rate())))
        self.absolutefuel_per_step = np.vstack((delta_fuel, self.absolutefuel_per_step))

    def get_delta_variables(self, boat, wind, bs):
        pass

    def get_delta_variables_netCDF_last_step(self, boat, wind, bs):
        pass

    def final_pruning(self):
        pass

    def update_dist(self, delta_time, bs):
        pass

    def check_for_positive_constraints(self, constraint_list):
        have_pos_points = constraint_list.have_positive()
        if not have_pos_points:
            self.finish_temp = self.finish
            self.start_temp = self.start
            self.gcr_course_temp = self.gcr_course
            return

        constraint_list.init_positive_lists(self.start, self.finish)
        self.finish_temp = constraint_list.get_current_destination()
        self.start_temp = constraint_list.get_current_start()
        self.gcr_course_temp = self.calculate_gcr(self.start_temp, self.finish_temp) * u.degree

        logger.info('Currently going from')
        logger.info(self.start_temp)
        logger.info('to')
        logger.info(self.finish_temp)

    def check_destination(self):
        destination_lats = self.lats_per_step[0]
        destination_lons = self.lons_per_step[0]

        arrived_at_destination = (destination_lats == self.finish[0]) & (destination_lons == self.finish[1])
        if not arrived_at_destination:
            raise RuntimeError('Did not arrive at destination! Need further routing steps or lower resolution.')

    def check_positive_power(self):
        negative_power = self.absolutefuel_per_step.sum() < 0
        if negative_power.any():
            logging.error('Have negative values for power consumption. Needs to be checked!')
