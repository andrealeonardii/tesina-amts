"""Confronto storico di servizi giornalieri. Nessuna modifica ai turni."""
from collections import Counter, defaultdict
from itertools import groupby

from fleet import EEV_CNG, LABELS, scenario_fuel, vehicle_details
from history import ROUTES


def category(bus):
    # Serie con lunghezze documentate. Esclusi articolati e taglie ignote.
    n = int(bus) if bus.isdecimal() else 0
    if 1831 <= n <= 1849 or 2801 <= n <= 2887:
        return "compact"
    if (2401 <= n <= 2417 or 3401 <= n <= 3451 or 4201 <= n <= 4250
            or 4401 <= n <= 4406):
        return "standard"


def profiles(tracks, segment):
    from emissions import Estimate, grid
    results = {}
    for bus, track in tracks.items():
        fuel = scenario_fuel(bus)
        if not fuel:
            continue
        model = None
        if fuel == "Elettrico" and category(bus):
            model = Estimate("Gasolio" if category(bus) == "compact" else "Metano (CNG)", grid(), "VI")
        lines, shapes = Counter(), defaultdict(Counter)
        duration = stops = 0
        for (trip, route), points in groupby(track, key=lambda p: (p[3],p[4])):
            if not trip:
                continue
            points = list(points)
            line = LABELS.get(route, route) or "?"
            shape = ROUTES["trips"].get(trip)
            for a,b in zip(points,points[1:]):
                value = segment(a,b)
                if value is None:
                    if model:
                        model.flush()
                    continue
                dt,m = value
                duration += dt
                stops += int(len(b)>5 and b[5]=="stopped" and a[5]!="stopped")
                lines[line] += m/1000
                if shape in ROUTES["shapes"]:
                    shapes[line][shape] += m
                if model:
                    model.add(a,b,dt,m)
            if model:
                model.flush()
        km = sum(lines.values())
        if not km:
            continue
        line = lines.most_common(1)[0][0]
        start,end = track[0][0],track[-1][0]
        results[bus] = dict(km=round(km,6), line=line, lines={r:round(k,6) for r,k in lines.items() if k},
                            shapes=[s for s,m in shapes[line].most_common() if m],
                            start=start, end=end, coverage=round(duration/(end-start),4),
                            speed=round(km*3600/duration,2), stops=stops,
                            proxy=model.result()[:4] if model else None)
    return results


def compare(days):
    routes = defaultdict(Counter)
    maxima = Counter()
    masses = defaultdict(Counter)
    by_line = defaultdict(Counter)
    geometry = defaultdict(Counter)
    for day, profiles_day, env in days:
        for bus,p in profiles_day.items():
            geometry[p["line"]].update(p["shapes"])
            maxima[bus] = max(maxima[bus], p["km"])
            routes[bus].update(p["lines"])
            for line,km in p["lines"].items():
                by_line[line][scenario_fuel(bus)] += km
        for bus,values in env.items():
            masses[bus].update(dict(enumerate(values[:4])))
    total = [sum(v[i] for v in masses.values()) for i in range(4)]
    def score(bus):
        return sum(masses[bus][i]/(total[i] or 1) for i in (0,2,3))
    chosen = sorted(masses, key=lambda b:(-score(b),int(b)))[:int(len(masses)*.2+.5)]
    saved = [sum(masses[b][i] for b in chosen) for i in range(4)]
    swaps = []
    for day, profiles_day, env in days:
        candidates = []
        eligible = {b:p for b,p in profiles_day.items() if category(b) and p["km"]>=40
                    and p["coverage"]>=.5 and p["line"]!="?" and p["lines"][p["line"]]>=.7*p["km"]}
        electric = {b:p for b,p in eligible.items() if p["proxy"] and vehicle_details(b)["confidence"]=="confirmed"}
        for t,a in eligible.items():
            if t not in env:
                continue
            for e,b in electric.items():
                if category(t)!=category(e) or a["line"]==b["line"] or not b["km"]<a["km"]<=maxima[e]:
                    continue
                if min(a["end"],b["end"])-max(a["start"],b["start"])<10800:
                    continue
                if min(routes[e][a["line"]],routes[t][b["line"]])<10:
                    continue
                after = b["proxy"]
                if vehicle_details(t).get("euro")=="EEV":
                    after = [g*b["km"] for g in EEV_CNG]
                gain = [env[t][i]-after[i] for i in range(4)]
                if gain[0]>0 and gain[2]>0:
                    candidates.append((gain,t,e))
        used = set()
        for gain,t,e in sorted(candidates,key=lambda x:(-x[0][0],x[1],x[2])):
            if used.intersection((t,e)):
                continue
            used.update((t,e))
            pair = []
            for bus,other in ((t,e),(e,t)):
                p = profiles_day[bus]
                shapes = p["shapes"] or [s for s,_ in geometry[p["line"]].most_common(2)]
                pair.append(dict(bus=bus,shapes=shapes,fallback=not p["shapes"],
                                 **{k:p[k] for k in ("km","line","speed","stops","coverage","start","end")},
                                 share=p["lines"][p["line"]]/p["km"], prior=routes[other][p["line"]]))
            swaps.append(dict(day=str(day),pair=pair,gain=gain,limit=maxima[e]))
    swaps.sort(key=lambda s:-s["gain"][0])
    return dict(total=total,chosen=chosen,saved=saved,swaps=swaps,
                reassigned=[sum(s["gain"][i] for s in swaps) for i in range(4)],
                lines=by_line,days=[str(d) for d,_,_ in days],
                shapes={s:ROUTES["shapes"][s] for swap in swaps for p in swap["pair"] for s in p["shapes"]
                        if s in ROUTES["shapes"]})
