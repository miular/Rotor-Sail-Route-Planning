"""Run the standalone, verified Mediterranean model."""
import argparse
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

sys.dont_write_bytecode = True
LOCAL = Path(__file__).resolve().parent
class Tee:
    def __init__(self, stream, log):
        self.stream, self.log = stream, log

    def write(self, value):
        self.log.write(value)
        return self.stream.write(value)

    def flush(self):
        self.log.flush()
        self.stream.flush()


def bootstrap():
    from build import verify
    verify()
    if sys.version_info[:2] != (3,10):
        raise RuntimeError('Use Python 3.10')
    import WeatherRoutingTool
    if Path(WeatherRoutingTool.__file__).resolve().parent != LOCAL/'WeatherRoutingTool':
        raise ImportError('Unexpected WeatherRoutingTool location')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=LOCAL / "config.json")
    parser.add_argument("--job", help="Isolated V1.7 task identifier")
    parser.add_argument("--check", action="store_true", help="Import and validate configuration without routing")
    parser.add_argument('--dataset',choices=['med'],help='Override the configured local files')
    parser.add_argument('--crop',type=float,help='Explicit search margin around endpoints, degrees')
    parser.add_argument('--hours',type=int,help='Time span to retain with --crop, in hours')
    args = parser.parse_args()
    if (args.crop is None)!=(args.hours is None):parser.error('--crop and --hours must be used together')
    bootstrap()
    from WeatherRoutingTool.config import Config, set_up_logging
    from WeatherRoutingTool.execute_routing import execute_routing
    config_path = args.config.resolve()
    data = json.loads(config_path.read_text())
    if data["DATA_MODE"] != "from_file" or data["ALGORITHM_TYPE"] != "isofuel":
        raise ValueError("This minimal offline runner supports from_file + isofuel only")
    if data.get("ROUTE_POSTPROCESSING") or set(data["CONSTRAINTS_LIST"]) != {
        "land_crossing_global_land_mask", "water_depth", "on_map"
    }:
        raise ValueError("This runner requires the three original offline constraints without DB postprocessing")
    output = LOCAL / "output" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    import math
    import re
    if data['BOAT_TYPE'] != 'direct_power_method' or data['ISOCHRONE_NUMBER_OF_ROUTES'] != 1:
        raise ValueError('Only a single DirectPowerBoat route is supported')
    for key in ('BOAT_SPEED','BOAT_SMCR_POWER','BOAT_FUEL_RATE','DELTA_FUEL','BOAT_LENGTH',
                'BOAT_BREADTH','BOAT_HBR','BOAT_DRAUGHT_FORE','BOAT_DRAUGHT_AFT'):
        if not math.isfinite(data[key]) or data[key] <= 0:
            raise ValueError(key)
    clearance = data.get('BOAT_UNDER_KEEL_CLEARANCE',20)
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError('Invalid keel clearance')
    if args.job:
        if not re.fullmatch('[a-f0-9]{16}',args.job):
            raise ValueError('Invalid job ID')
        output = LOCAL/'output'/args.job
    output.mkdir(parents=True, exist_ok=False)
    (output / "figures").mkdir(exist_ok=True)
    console = (output / "console.log").open("w", buffering=1)
    sys.stdout, sys.stderr = Tee(sys.stdout, console), Tee(sys.stderr, console)
    from datasets import select,metadata,crop
    if args.dataset:select(data,args.dataset)
    for key in ["DEPTH_DATA", "WEATHER_DATA"]:
        data[key] = str((config_path.parent / data[key]).resolve())
        if not Path(data[key]).is_file():
            raise FileNotFoundError(data[key])
    provenance={}
    if args.crop is not None:
        provenance['source']=crop(data,args.crop,args.hours,output)
    meta=metadata(data)
    data['DELTA_TIME_FORECAST']=meta['step_hours']
    data['DEFAULT_MAP']=[f(a,b) for a,b,f in zip(data['DEFAULT_MAP'],meta['bounds'],(max,max,min,min))]
    (output/'dataset.json').write_text(json.dumps(dict(provenance,active=meta),indent=2))
    data["ROUTE_PATH"] = str(output)
    data["COURSES_FILE"] = str(output / "courses.nc")
    resolved = output / "config.resolved.json"
    (output/'manifest.json').write_bytes((LOCAL/'manifest.json').read_bytes())
    resolved.write_text(json.dumps(data, indent=2))
    os.environ["WRT_OUTPUT_PATH"] = str(output)
    os.chdir(output)
    set_up_logging(str(output / "info.log"), str(output / "warnings.log"), stream=sys.stdout)
    config = Config(file_name=str(resolved))
    config.print()
    print(f"OUTPUT_DIR={output}", flush=True)
    if args.check:
        print("Import/configuration check passed", flush=True)
        return
    status = {"started_utc": datetime.now(timezone.utc).isoformat(), "status": "running"}
    (output / "status.json").write_text(json.dumps(status, indent=2))
    preflight={}
    stage = "起终点与可用航时检查"
    try:
        from environment import inspect, land_at
        preflight = inspect(data, land_at)
        (output/'preflight.json').write_text(json.dumps(preflight,ensure_ascii=False,indent=2))
        if preflight['errors']:
            raise ValueError('。'.join(preflight['errors']))
        print(f"绕行航时下限 {preflight['water_lower_bound_hours']:.2f} h，按标称功率估计需 {preflight['nominal_fuel_kg']:.0f} kg，建议预留 {preflight['recommended_steps']} 步。",flush=True)
        stage = "航线搜索与导出"
        route = execute_routing(config)
        stage = "独立验收与图表生成"
        from summarize import summarize
        summary = summarize(output / "min_time_route.json", data)
        summary["preflight"]=preflight
        from acceptance import validate
        validate(output, data, route, summary)
        (output / "summary.json").write_text(json.dumps(summary, indent=2))
        if not summary["arrived"]:
            raise RuntimeError("Algorithm returned a route that does not reach the configured destination")
        if not summary["validation"]["passed"]:
            v=summary['validation']
            raise RuntimeError(f"独立验收未通过。陆地 {v['land_sample_count']} 点，浅水 {v['shallow_sample_count']} 点，最浅 {v['minimum_sampled_depth_m']:.2f} m，无效风场 {v['wind_invalid_count']} 点。首处违规 {v['first_30_violations'][:1]}。请缩小步长或移动航点。")
        from charts import render
        render(output)
        status["status"] = "success"
        print(json.dumps(summary, indent=2), flush=True)
    except BaseException as exc:
        from diagnostics import failure
        console.flush()
        status.update(failure(exc, stage, data, (output/"console.log").read_text(errors="replace")))
        if '已用完' in str(exc) and preflight.get('recommended_steps',0)>data['ISOCHRONE_MAX_ROUTING_STEPS']:
            status['error']+=f"\n按标称功率和 20% 余量估算，建议至少 {preflight['recommended_steps']} 步。请同时核对预报时段。"
        print(status["error"], file=sys.stderr, flush=True)
        raise
    finally:
        status["finished_utc"] = datetime.now(timezone.utc).isoformat()
        (output / "status.json").write_text(json.dumps(status, indent=2))


if __name__ == "__main__":
    main()
