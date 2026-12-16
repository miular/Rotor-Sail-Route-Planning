"""No downloads: deterministic checks for the V1.7 dataset contract."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import xarray as xr
from datasets import HERE,metadata,select,crop,WIND
from environment import inspect,land_at,wind_at,wind_at_height,coverage,weather
from navigation import via_water,near_coast

def config(key='med'):
    return select(json.loads((HERE/'config.json').read_text()),key)

class EnvironmentTests(unittest.TestCase):
    def test_linear_field_and_zero_weight(self):
        values=np.array([[[0.,2.],[4.,6.]],[[8.,10.],[12.,14.]]])
        t=np.array(['2025-04-01T00','2025-04-01T01'],dtype='datetime64[ns]')
        ds=xr.Dataset({k:(('time','latitude','longitude'),values.copy()) for k in WIND},
                      coords=dict(time=t,latitude=[37.,38.],longitude=[1.,2.]))
        ds[WIND[1]]*=-1
        np.testing.assert_allclose(wind_at(ds,37.5,1.5,'2025-04-01T00:30'),[7,-7])
        np.testing.assert_allclose(wind_at(ds,38.,2.,t[-1]),[14,-14])
        ds[WIND[0]].values[0,0,0]=np.nan
        self.assertTrue(np.isnan(wind_at(ds,37.5,1.5,'2025-04-01T00:30')[0]))
        self.assertFalse(coverage(ds,[37.5],[1.5],['2025-04-01T00:30'])[0][0])
        np.testing.assert_allclose(wind_at(ds,38.,2.,t[-1]),[14,-14])
        self.assertTrue(np.isnan(wind_at(ds,37.,1.,'2025-03-31T23:59')).all())

    def test_height(self):
        w=config()['WEATHER_DATA']
        def at(h):return wind_at_height(w,[39.4],[10.5],['2025-04-03T12:45'],h)
        self.assertTrue(np.isfinite(at(10)).all())
        with self.assertRaises(ValueError):at(21)
        with self.assertRaises(ValueError):wind_at_height(config('med')['WEATHER_DATA'],39,10,'2025-04-01T01',20)

    def test_missing_time_and_bad_unit(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            cfg=config('med')
            with xr.open_dataset(cfg['WEATHER_DATA']) as f:
                ds=f.load()
            cfg['WEATHER_DATA']=str(Path(tmp)/'test.nc')
            ds.isel(time=[0,1,3]).to_netcdf(cfg['WEATHER_DATA'])
            with self.assertRaisesRegex(ValueError,'时次'):metadata(cfg)
            ds[WIND[0]].attrs['units']='kn'
            ds.to_netcdf(cfg['WEATHER_DATA'])
            with self.assertRaisesRegex(ValueError,'单位'):metadata(cfg)

    def test_crop_with_halo(self):
        cfg=config('med')
        orig=weather(cfg['WEATHER_DATA'])
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            crop(cfg,1.,15,Path(tmp))
            subset=weather(cfg['WEATHER_DATA'])
            self.assertLess(subset.time.size,orig.time.size)
            self.assertLess(subset.longitude.size,orig.longitude.size)
            args=([38.25],[13.417],['2025-04-01T11:11'])
            np.testing.assert_allclose(wind_at(subset,*args),wind_at(orig,*args))

    def test_crossing_lower_bound(self):
        cfg=config()
        cfg.update(DEFAULT_ROUTE=[37.25671,3.40326,41.91413,11.92146],DEPARTURE_TIME='2025-04-29T05:11Z')
        r=inspect(cfg,land_at)
        self.assertLess(r['earliest_hours'],r['available_hours'])
        self.assertGreater(r['water_lower_bound_hours'],r['available_hours'])
        self.assertIn('陆地绕行',r['errors'][0])
        cfg['DEPARTURE_TIME']='2025-04-03T12:11Z'
        self.assertFalse(inspect(select(cfg,'med'),land_at)['errors'])

    def test_budget_advisory(self):
        cfg=config()
        cfg.update(DEFAULT_ROUTE=[39.35144,2.61222,41.75071,9.65444],DELTA_FUEL=250,ISOCHRONE_MAX_ROUTING_STEPS=90)
        r=inspect(cfg,land_at)
        self.assertEqual(r['recommended_steps'],120)
        self.assertEqual(r['budget_kg'],22500)
        self.assertFalse(r['errors'])

    def test_absent_aux_fields(self):
        cfg=config('med')
        ds=weather(cfg['WEATHER_DATA'])
        ok,gaps=coverage(ds,[36.],[0.],['2025-04-01T11:11'],True)
        self.assertTrue(ok.all())
        self.assertEqual(gaps['VHM0'],1)
        self.assertTrue(land_at(90.,0.))
        self.assertTrue(near_coast(np.array([39.12503]),np.array([9.60808]))[0])

    def test_whole_month(self):
        cfg=config('med')
        m=metadata(cfg)
        self.assertEqual((m['frames'],m['step_hours']),(720,1))
        self.assertEqual(m['bounds'],[30,-6,46,37])
        self.assertEqual(m['time_end'],'2025-04-30T23:00Z')
        self.assertFalse(sum(m['wind_missing'].values()))
        hourly=weather(cfg['WEATHER_DATA'])
