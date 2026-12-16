from datetime import datetime
from WeatherRoutingTool.ship.ship import DirectPowerBoat
from WeatherRoutingTool.weather import WeatherCondFromFile
from WeatherRoutingTool.constraints.constraints import ConstraintsListFactory
from WeatherRoutingTool.algorithms.isofuel import IsoFuel
from WeatherRoutingTool.utils.maps import Map


def execute_routing(config):
    area = Map(*config.DEFAULT_MAP)
    departure = datetime.strptime(config.DEPARTURE_TIME, '%Y-%m-%dT%H:%MZ')
    weather = WeatherCondFromFile(departure, config.TIME_FORECAST, config.DELTA_TIME_FORECAST)
    weather.set_map_size(area)
    weather.read_dataset(config.WEATHER_DATA)
    weather.check_units()
    boat = DirectPowerBoat(file_name=config.CONFIG_PATH)
    boat.load_data()
    boat.print_init()
    constraints = ConstraintsListFactory.get_constraints_list(
        config.CONSTRAINTS_LIST, data_mode=config.DATA_MODE,
        min_depth=boat.get_required_water_depth(), map_size=area, depthfile=config.DEPTH_DATA)
    search = IsoFuel(config)
    search.print_init()
    route = search.execute_routing(boat, weather, constraints)
    route.return_route_to_API(config.ROUTE_PATH + '/' + str(route.route_type) + '.json')
    return route
