"""Export the regional overview and finished track without external tile requests."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def render(output):
    root = Path(__file__).parent
    land = json.loads((root/'data/coast.json').read_text())[-1]
    points = json.loads((output/'min_time_route.json').read_text())['features']
    lon, lat = np.array([p['geometry']['coordinates'] for p in points]).T
    fig, ax = plt.subplots(figsize=(11, 6), layout='constrained', dpi=140)
    ax.set_facecolor('#e4f3fc')
    for polygon in land:
        x, y = np.array(polygon[0]).T
        ax.fill(x, y, color='#e6e5da', ec='#9daaa8', lw=.5)
    pad = max(.25, np.ptp(lat)*.14, np.ptp(lon)*.09)
    ax.set(xlim=(lon.min()-pad, lon.max()+pad), ylim=(lat.min()-pad, lat.max()+pad),
           xlabel='Longitude (°E)', ylabel='Latitude (°N)',
           aspect=1/np.cos(np.deg2rad(lat.mean())), title='Mediterranean  /  Endpoint overview')
    ax.grid(color='white', lw=.7)
    for i, label, color in [(0,'Departure','#128165'),(-1,'Destination','#c34924')]:
        ax.scatter(lon[i],lat[i],s=88,c=color,edgecolors='white',zorder=4,label=label)
    ax.legend(loc='best')
    fig.text(.99,.01,'Natural Earth   /   Research only',ha='right',color='#536680',size=8)
    fig.savefig(output/'figures/fig0.png')
    ax.plot(lon,lat,'o-',ms=3,lw=2,color='#14549f',label='IsoFuel')
    ax.set_title('IsoFuel  /  '+points[0]['properties']['time']+' UTC')
    ax.legend(loc='best')
    fig.savefig(output/'figures/fig_final_route.png')
    plt.close(fig)
