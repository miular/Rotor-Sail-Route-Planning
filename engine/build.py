"""Check the release source and data before importing the routing engine."""
from pathlib import Path
import hashlib
import json

HERE = Path(__file__).resolve().parent

def digest(path):
    with path.open('rb') as file:
        h = hashlib.sha256()
        for chunk in iter(lambda: file.read(1048576), b''):
            h.update(chunk)
        return h.hexdigest()

def inputs():
    return sorted([*HERE.glob('*.py'), *HERE.glob('WeatherRoutingTool/**/*.py'),
                   *HERE.glob('data/*'), *HERE.parent.glob('web/*.py'),
                   *HERE.parent.glob('web/static/*'), HERE/'config.json'])

def snapshot():
    return {str(p.relative_to(HERE.parent)):digest(p) for p in inputs() if p.is_file() and p.name != "med-wind.nc"}

def assemble_wind():
    """Restore the original NetCDF atomically, including on concurrent starts."""
    from tempfile import TemporaryDirectory
    from shutil import copyfileobj

    data = HERE/'data'
    target = data/'med-wind.nc'
    expected = json.loads((data/'med.json').read_text())['sha256'][target.name]
    if target.exists() and digest(target) == expected:
        return
    with TemporaryDirectory(dir=data) as tmp:
        merged = Path(tmp)/target.name
        with merged.open('wb') as out:
            for suffix in ('.part00', '.part01'):
                with (data/(target.name+suffix)).open('rb') as part:
                    copyfileobj(part, out)
        if digest(merged) != expected:
            raise RuntimeError('Failed to verify reconstructed ERA5 NetCDF')
        merged.replace(target)


def verify():
    pins = json.loads((HERE/'manifest.json').read_text())
    if not pins:
        raise RuntimeError('Empty manifest')
    for name, expected in pins.items():
        if digest(HERE.parent/name) != expected:
            raise RuntimeError('Release checksum mismatch: '+name)
    assemble_wind()

if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['--record']:
        (HERE/'manifest.json').write_text(json.dumps(snapshot(),indent=2)+'\n')
    verify()
