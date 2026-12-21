"""Stima allo scarico per tratti GPS. Tutte le masse interne sono in grammi."""
from collections import defaultdict
from datetime import datetime
from math import floor

from fleet import EEV_CNG, distance
from gtfs_report import ROME

# Lettura grafica approssimata, DOI 10.3390/atmos16030293, figg. 10–12.
# Nodi 10,20,...,70 km/h. MJ/km, NOx e CO in g/km, g CO2/MJ e PM g/km
# (ultimi due parametri derivati da VTT-CR-00544-19, tabella 1).
CURVES = {
    "Gasolio": ([22.8,14.2,11.9,11.2,11.25,12.1,14.9],
                [2.30,1.90,1.60,1.36,1.19,1.07,1.01],
                [.60,.47,.38,.28,.31,.36,.38], 1117/15.2, .017),
    "Metano (CNG)": ([28.8,19.1,15.7,14.2,13.2,12.6,12.1],
                     [.79,.55,.41,.26,.20,.18,.16],
                     [1.17,.89,.84,.82,.77,.71,.66], 1068/19.4, .025),
}


def factors(fuel, speed, euro=None):
    if euro == "EEV" and fuel == "Metano (CNG)":
        return EEV_CNG
    x = max(0, min(6, speed / 10 - 1))
    i = min(5, int(x))

    def interpolate(values):
        return values[i] + (x-i)*(values[i+1]-values[i])

    energy, nox, co, intensity, pm = CURVES[fuel]
    return interpolate(energy)*intensity, interpolate(co), interpolate(nox), pm


def grid():
    return defaultdict(lambda: [0.0]*4)


class Estimate:
    """Finestre da 200 m, più un eventuale residuo per tratto continuo."""
    def __init__(self, fuel, cells, euro=None):
        self.euro = euro
        self.fuel = fuel
        self.cells = cells
        self.total = [0.0]*4
        self.centre_km = self.low = self.high = self.centre = self.seconds = self.dwell = 0
        self.reset()

    def reset(self):
        self.m = self.dt = self.stopped = 0
        self.parts = []

    def add(self, a, b, dt, metres):
        if not metres:
            self.dt += dt
            self.stopped += dt
            return
        done = 0
        while done < metres:
            if self.m >= 200 - 1e-8:
                self.flush()
            length = min(200-self.m, metres-done)
            fraction = (done+length/2)/metres
            lat, lon = (a[k]+fraction*(b[k]-a[k]) for k in (1,2))
            hour = datetime.fromtimestamp(a[0]+dt*fraction, ROME).hour
            self.parts.append((hour, lat, lon, length/1000))
            self.m += length
            self.dt += dt*length/metres
            done += length

    def flush(self):
        if self.m:
            speed = 3.6*self.m/self.dt
            self.seconds += self.dt
            self.dwell += self.stopped
            self.low += self.m/1000 if speed < 10 else 0
            self.high += self.m/1000 if speed > 70 else 0
            rates = factors(self.fuel, speed, self.euro)
            for h, lat, lon, km in self.parts:
                cell = self.cells[h, floor(lat/.0045), floor(lon/.00567)]
                for i, rate in enumerate(rates):
                    cell[i] += km*rate
                    self.total[i] += km*rate
                if distance((lat,lon),(37.5025,15.0872)) <= 1000:
                    self.centre += km*rates[2]
                    self.centre_km += km
        self.reset()

    def result(self):
        return [round(x, 6) for x in (*self.total, self.low, self.high,
                                      self.centre, self.seconds, self.dwell, self.centre_km)]
