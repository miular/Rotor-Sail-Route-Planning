import importlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from run_local import bootstrap, LOCAL
os.environ.update(MPLCONFIGDIR=str(LOCAL/'cache/matplotlib'), MPLBACKEND='Agg',XDG_CACHE_HOME=str(LOCAL/'cache'))
bootstrap()
import build
import numpy as np
import xarray as xr
from astropy import units as u
from reliability import valid_performance, best_candidate, sample_legs, wave_angle
from WeatherRoutingTool.constraints.constraints import WaterDepth, ConstraintsList, ConstraintPars
from WeatherRoutingTool.ship.ship import DirectPowerBoat
from WeatherRoutingTool.routeparams import RouteParams
from acceptance import replay


class Contracts(unittest.TestCase):
    def test_isolation(self):
        import WeatherRoutingTool.ship.shipparams as original
        self.assertEqual(Path(original.__file__).resolve(),LOCAL/'WeatherRoutingTool/ship/shipparams.py')

    def test_tamper(self):
        with patch.object(build,'digest',return_value='bad'),self.assertRaises(RuntimeError):
            build.verify()

    def test_candidates(self):
        self.assertEqual(best_candidate([False,True,True,True,True],[False,True,False,False,False],
                                       np.array([1,2,np.nan,-1,4])),4)
        with self.assertRaises(RuntimeError):
            best_candidate([False,True],[False,True],np.array([1,2]))

    def test_bounds(self):
        a=np.array([np.inf,np.nan,-1,0,1,2,3])
        np.testing.assert_array_equal(valid_performance(a,1,2),[0,0,0,0,1,1,0])
        np.testing.assert_array_equal(valid_performance(1,a,2),[0,0,0,0,1,1,1])

    def test_depth(self):
        depth=WaterDepth.__new__(WaterDepth)
        depth.min_depth=30
        depth.depth_data=xr.Dataset({'z':(('latitude','longitude'),[[-31.,-29.],[-31.,-29.]])},
                                    coords={'latitude':[1,2],'longitude':[1,2]})
        np.testing.assert_array_equal(depth.constraint_on_point([1.,1.,3.],[1.,2.,1.],None),[0,1,1])

    def test_spacing(self):
        x,y,ids,offsets=sample_legs([0.,0.],[0.,0.],[0.,0.],[.001,.1],250)
        self.assertEqual(offsets[1],2)
        self.assertGreater(len(x),44)
        self.assertLessEqual(np.diff(x).max()*111320,250.01)
        self.assertEqual(x[-1],.1)
        constraints=ConstraintsList(ConstraintPars())
        with patch.object(constraints,'safe_endpoint',side_effect=lambda y,x,*_: (x==0)|(x==.1)|((x>.043)&(x<.047))):
            blocked=constraints.safe_crossing_discrete([0.]*3,[0.,.09,.02],[0.]*3,[.01,.1,.08],None,[False]*3)
            self.assertTrue(blocked.all())

    def test_weather(self):
        boat=DirectPowerBoat.__new__(DirectPowerBoat)
        boat.weather_path=str(LOCAL/'data/med-wind.nc')
        t=['2025-04-01T11:11']
        self.assertTrue(boat.weather_at([39.05431],[9.20104],t,True)[0])
        for lat,lon,time in [(38.,-7.,t),(38.,8.,['2026-01-01'])]:
            self.assertFalse(boat.weather_at([lat],[lon],time,True)[0])
            with self.assertRaises(ValueError):
                boat.evaluate_weather(None,[lat],[lon],time)

    def test_angles(self):
        self.assertAlmostEqual(wave_angle(180,'degree').value,np.pi)
        self.assertEqual(wave_angle(1,'rad').value,1)
        with self.assertRaises(ValueError):
            wave_angle(10,None)
        boat=DirectPowerBoat.__new__(DirectPowerBoat)
        h,w=np.array([0,0])*u.deg,np.array([350,10])*u.deg
        np.testing.assert_equal(boat.get_signed_relative_wind_dir(h,w).value,[-10,10])
        np.testing.assert_equal(boat.get_relative_wind_dir(h,w).value,[10,10])


class RealRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ['V1_RESULT']) if 'V1_RESULT' in os.environ else sorted((LOCAL/'output').glob('*/min_time_route.json'))[-1].parent
        cls.route=RouteParams.from_file(str(root/'min_time_route.json'))
        cls.config=json.loads((root/'config.resolved.json').read_text())
        cls.boat=DirectPowerBoat(file_name=str(root/'config.resolved.json'))
        cls.boat.load_data()

    def test_count_fuel(self):
        r=self.route
        self.assertEqual(len(r.lats_per_step),r.count+1)
        for v in (r.ship_params_per_step.power,r.dists_per_step,r.course_per_step,r.get_fuel_per_dist()):
            self.assertEqual(len(v),r.count)
        kg=r.get_fuel_per_dist().to_value(u.kg)
        self.assertGreater(kg[-1],0)
        self.assertAlmostEqual(r.get_full_fuel().to_value(u.kg),sum(kg))

    def test_last_leg(self):
        r=self.route
        last=replay(r,self.boat,self.config)
        self.assertAlmostEqual(last['fuel_kg'],r.get_fuel_per_dist()[-1].value)
        r.ship_params_per_step.power[-1]*=1.1
        try:
            with self.assertRaises(AssertionError):
                replay(r,self.boat,self.config)
        finally:
            r.ship_params_per_step.power[-1]/=1.1


class ApparentWind(unittest.TestCase):
    def setUp(self):
        self.boat = DirectPowerBoat.__new__(DirectPowerBoat)
        self.boat.speed = 6*u.m/u.s

    def test_float32_apparent_wind(self):
        # Actual float32 wind from the failing candidate. Cross-check against
        # the complex vector in the ship's frame.
        v = np.array([6.166573524475098], dtype='float32')
        a = np.array([166.6851614210708])
        expected = 6+float(v[0])*np.exp(1j*np.deg2rad(a))
        got = self.boat.get_apparent_wind(v*u.m/u.s,a*u.deg)
        np.testing.assert_allclose(got['app_wind_angle'].to_value(u.rad),np.angle(expected),atol=1e-12,rtol=0)
        np.testing.assert_allclose(got['app_wind_speed'].value,np.abs(expected),atol=1e-12,rtol=0)

    def test_calm_following_and_beam(self):
        with np.errstate(all='raise'):
            got = self.boat.get_apparent_wind(np.array([0,6,7,3,10,6])*u.m/u.s,
                                              np.array([0,180,180,180,np.degrees(np.arccos(-.6)),0])*u.deg)
        np.testing.assert_allclose(got['app_wind_speed'].value,[6,0,1,3,8,12],atol=1e-12)
        np.testing.assert_allclose(got['app_wind_angle'].value,[0,0,180,0,90,0],atol=1e-12)

    def test_invalid(self):
        for speed,angle in [(np.nan,0),(-1,0),(1,np.inf)]:
            with self.assertRaisesRegex(ValueError,'候选索引 0'):
                self.boat.get_apparent_wind([speed]*u.m/u.s,[angle]*u.deg)

    def test_diagnostics(self):
        from diagnostics import failure
        try:
            raise AssertionError()
        except AssertionError as exc:
            info = failure(exc,'航线搜索',{'DELTA_FUEL':800},'INFO Step 23\n')
        self.assertEqual(info['step'],23)
        self.assertIn('test_v1.py',info['error'])
        self.assertIn('800 kg',info['error'])


class V16(unittest.TestCase):
    def test_ties_and_rejected(self):
        from frontier import winners
        idx=winners(np.array([3.,3.,5.,2.,3.]),np.array([2,1,1,2,0]),[0,1,2],
                    np.array([False,False,True,False,False]))
        self.assertEqual(idx,[1,0])

    def test_wind_gap(self):
        from environment import WIND,coverage
        ds=xr.Dataset({k:(('time','latitude','longitude'),np.ones((2,2,2))) for k in [*WIND,'so']},
                      coords=dict(time=np.array(['2025-04-01','2025-04-02'],dtype='datetime64[ns]'),
                                  latitude=[38,39],longitude=[1,2]))
        ds['so'].values[0,0,0]=np.nan
        ds[WIND[0]].values[0,0,1]=np.nan
        ok,missing=coverage(ds,[38,38],[1,2],['2025-04-01']*2,True)
        self.assertEqual(ok.tolist(),[True,False])
        self.assertEqual(missing['so'],1)
        self.assertEqual(missing['VHM0'],2)

    def test_endpoint(self):
        from environment import inspect,land_at
        cfg=json.loads((LOCAL/'config.json').read_text())
        for key in ['WEATHER_DATA','DEPTH_DATA']:
            cfg[key]=str(LOCAL/cfg[key])
        cfg['DEFAULT_ROUTE']=[40.74049,14.22706,39.05431,9.20104]
        result=inspect(cfg,land_at)
        self.assertFalse(result['errors'])
        self.assertIn('so',result['points'][1]['auxiliary_missing'])
        cfg['DEFAULT_ROUTE'][2:]=[40.,9.]
        self.assertIn('终点在陆地',str(inspect(cfg,land_at)['errors']))
        cfg['DEPARTURE_TIME']='2025-04-30T22:59Z'
        self.assertIn('直达至少',str(inspect(cfg,land_at)['errors']))

    def test_narrow_interpolated_minimum(self):
        from reliability import refine_shoals
        x,y,ids,_=sample_legs([38.],[4.],[38.],[4.001],125.)
        def depth(point):
            return np.where(abs(point[1]-4.0005)<.00008,-29.,-31.)
        z=depth((y,x))
        self.assertGreaterEqual(-z.max(),30)
        np.testing.assert_equal(refine_shoals(x,y,ids,np.array([False]),z,30,depth),[0])


class IntegrationTests(unittest.TestCase):
    def test_coast_crossing(self):
        from environment import land_at
        y,x,b,a=[39.106630600795135],[9.600330308627539],[39.2991149410066],[9.681683351499846]
        X,Y,*_=sample_legs(y,x,b,a,125)
        self.assertFalse(land_at(Y,X).any())
        X,Y,*_=sample_legs(y,x,b,a,5)
        self.assertEqual(land_at(Y,X).sum(),14)
        constraints=ConstraintsList(ConstraintPars())
        self.assertTrue(constraints.safe_crossing_discrete(y,x,b,a,None,[False])[0])
        self.assertEqual(constraints.failed_legs['岸线加密复核未通过'],1)

    def test_constant_power_and_partial_finish(self):
        from integration import advance,integrate
        from environment import WIND
        from types import SimpleNamespace
        ts=np.asarray(['2025-04-01T12','2025-04-01T15'],dtype='datetime64[ns]')
        ds=xr.Dataset({k:(('time','latitude','longitude'),np.zeros((2,2,2))) for k in WIND},
                      coords={'time':ts,'latitude':[37.,42.],'longitude':[1.,15.]})
        boat=SimpleNamespace(speed=6*u.m/u.s,max_power=6000*u.W,fuel_rate=.0001*u.kg/u.W/u.s,
             weather_grid=lambda:ds,get_power=lambda r:np.full(len(r),5000.)*u.W,
             get_wind_resistance=lambda x,y,c:{'r_wind':np.zeros(len(c))*u.N})
        params=SimpleNamespace(fuel_rate=np.array([.6,.6])*u.kg/u.s)
        args=(np.array([39.,39.]),np.array([6.,6.]),np.repeat(ts[0],2),np.array([90.,90.]))
        seconds,finish,ok=advance(boat,params,*args,np.array([False,True]),np.array([12000.,600.]),500.)
        self.assertTrue(ok.all())
        np.testing.assert_allclose(seconds,[1000,100])
        np.testing.assert_array_equal(finish,[False,True])
        np.testing.assert_allclose(params.fuel_rate.value*seconds,[500,50])
        boat.max_power=4999*u.W
        self.assertFalse(integrate(boat,*args,seconds)[3].any())

    def test_bad_first_arrival_keeps_alternative(self):
        from navigation import check_arrivals
        from types import SimpleNamespace
        from environment import EARTH
        origin=np.array([39.106630600795135,38.])
        x0=np.array([9.600330308627539,6.])
        x1=np.array([9.681683351499846,6.1])
        y1=np.array([39.2991149410066,38.1])
        start=np.array([['2025-04-01T11','2025-04-01T11']],dtype='datetime64[ns]')
        iso=SimpleNamespace(lons_per_step=x0[None,:],lats_per_step=origin[None,:],
             starttime_per_step=start,full_wind=True,guide=SimpleNamespace(required=30,depth=lambda p:-np.full(len(p[0]),1000.)))
        with patch('integration.integrate',return_value=(None,None,None,np.array([True]))):
            bad=check_arrivals(iso,[0,1],x1,y1,None,start[0]+np.timedelta64(1,'h'),None)
        self.assertEqual(bad,[0])
        self.assertEqual(best_candidate([True,True],[True,False],np.array([10,20])),1)
