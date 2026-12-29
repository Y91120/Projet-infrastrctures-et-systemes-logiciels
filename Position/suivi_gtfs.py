"""Estimation par course GTFS, à partir des passages annoncés par PRIM."""

from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
from math import hypot
from re import fullmatch
from statistics import median
from threading import Lock

import pandas as pd

from Trafic.trafic import services_actifs

VERROU = Lock()


@lru_cache(maxsize=2)
def coordonnees(gtfs):
    stops = pd.read_csv(gtfs / "stops.txt", usecols=["stop_id", "stop_name", "stop_lat", "stop_lon"])
    return {r.stop_id: (r.stop_name, (r.stop_lat, r.stop_lon))
            for r in stops.dropna().itertuples()}


@lru_cache(maxsize=16)
def preparer(gtfs, route, jour):
    veille = jour - pd.DateOffset(days=1)
    services = {date: services_actifs(date, gtfs) for date in (veille, jour)}
    trips = pd.read_csv(gtfs / "trips.txt", usecols=["route_id", "service_id", "trip_id"])
    trips = trips[trips.route_id == route].set_index("trip_id").service_id
    trips = trips[trips.isin(services[jour] | services[veille])]
    if trips.empty:
        return {}, {}
    s = pd.read_parquet(
        gtfs / "stop_times.parquet",
        columns=["trip_id", "stop_sequence", "stop_id", "arrival_time", "departure_time"],
        filters=[("trip_id", "in", trips.index.tolist())],
    )
    s = s.sort_values(["trip_id", "stop_sequence"])
    s["t"] = pd.to_timedelta(s.departure_time.fillna(s.arrival_time)).dt.total_seconds()
    courses = {}
    for trip, g in s.groupby("trip_id"):
        temps = g.t.tolist()
        if len(temps) < 2 or not g.t.is_monotonic_increasing:
            continue
        # Un départ après minuit peut être noté 25:00 dans le service de la veille.
        for date, actifs in services.items():
            if trips.at[trip] not in actifs or (date == veille and temps[-1] < 86400):
                continue
            debut = date.timestamp()
            courses[date, trip] = g.stop_id.tolist(), [debut + t for t in temps]
    return courses, indexer(courses)


def indexer(courses):
    index = defaultdict(list)
    for cle, (arrets, temps) in courses.items():
        for i, (a, t) in enumerate(zip(arrets, temps)):
            index[a, arrets[-1]].append((t, cle, i))
    for v in index.values():
        v.sort()
    return index


def observations(df):
    for r in df.itertuples():
        heure = r.expected_departure if pd.notna(r.expected_departure) else r.expected_arrival
        if pd.isna(heure) or pd.isna(r.destination_ref) or pd.isna(r.stop_id):
            continue
        terminus = "IDFM:" + r.destination_ref.rstrip(":").split(":")[-1]
        yield "IDFM:" + str(r.stop_id), terminus, heure.timestamp(), r.journey_id


def associer(obs, index, now, fenetre=600):
    # Un passage ne peut servir qu'une fois. On laisse de côté les horaires ambigus.
    groupes = defaultdict(dict)
    for a, d, h, jid in obs:
        if not now - 120 <= h <= now + fenetre:
            continue
        candidats = index.get((a, d), [])
        if not candidats:
            continue
        # Sur Paris-Saclay, le numéro de course est commun à PRIM et au GTFS.
        # Même en retard, le bus ne doit pas être confondu avec le départ suivant.
        ref = fullmatch(r"526RDSACLAY:VehicleJourney::([0-9]+):LOC", str(jid))
        if ref:
            trip = "IDFM:RDSACLAY:" + ref[1]
            candidats = [(t, cle, i) for t, cle, i in candidats
                         if cle[1] == trip and abs(t - h) <= 300]
            if len(candidats) != 1:
                continue
        k = bisect_right(candidats, (h,))
        proches = sorted((abs(t - h), t, cle, i) for t, cle, i in candidats[max(k - 2, 0) : k + 2])
        ecart, t, cle, i = proches[0]
        if ecart > 300 or (len(proches) > 1 and proches[1][0] - ecart < 30):
            continue
        if i not in groupes[cle] or abs(groupes[cle][i][0]) > ecart:
            groupes[cle][i] = (h - t, jid)
    return groupes


def estimer(courses, groupes, now, memoire, minimum=2):
    for cle, (arrets, temps) in courses.items():
        if temps[0] > now + 300 or temps[-1] < now - 300:
            continue
        points = groupes.get(cle, {})
        centre = median([e for e, j in points.values()]) if points else 0
        bons = [i for i, (e, j) in points.items() if abs(e - centre) <= 90]
        avant = memoire.get(cle)
        if avant and now < avant[0]:
            continue
        if len(bons) >= minimum:
            retard = median([points[i][0] for i in bons])
            maj = now
        elif avant and now - avant[2] <= 90:
            retard, maj = avant[1:3]
        else:
            continue
        t = now - retard
        if avant:
            dt = now - avant[0]
            # Une révision ne doit ni faire reculer le bus ni le faire bondir.
            t = max(avant[3], min(t, avant[3] + 1.5 * dt))
        memoire[cle] = (now, now - t, maj, t)
        if not temps[0] <= t < temps[-1]:
            continue
        i = bisect_right(temps, t) - 1
        fraction = (t - temps[i]) / (temps[i + 1] - temps[i])
        yield cle, i, fraction, now - maj, len(bons), len(set(points[q][1] for q in bons)), now - t


@lru_cache(maxsize=16)
def suivi(gtfs, route, jour):
    return {}


def interpoler(trace, a, b, fraction, duree):
    direct = hypot((a[0]-b[0])*111195, (a[1]-b[1])*73200)
    if direct * 3.6 > 100 * duree:
        return None
    resultat = trace.point_et_distance(a, b, fraction)
    if resultat:
        point, longueur = resultat
        # Près d'une boucle, la projection peut faire un détour de plusieurs km.
        if longueur <= max(3 * direct, 500) and longueur * 3.6 <= 100 * duree:
            return point, "shape_interpolation"
    return tuple(x+(y-x)*fraction for x,y in zip(a,b)), "linear_interpolation"


def positions_ligne(df, heure, route, trace, gtfs):
    if df.empty:
        return []
    jour = heure.normalize()
    courses, index = preparer(gtfs, route, jour)
    if not courses:
        return []
    stops = coordonnees(gtfs)
    infos = {}
    for r in df.dropna(subset=["destination_ref"]).drop_duplicates("destination_ref").itertuples():
        infos["IDFM:" + r.destination_ref.rstrip(":").split(":")[-1]] = r

    now = heure.timestamp()
    groupes = associer(observations(df), index, now)
    with VERROU:
        memoire = suivi(gtfs, route, jour)
        positions = list(estimer(courses, groupes, now, memoire))

    bus = []
    for (date, trip), i, fraction, age, n, nb_ids, retard in positions:
        arrets, temps = courses[date, trip]
        ligne = infos.get(arrets[-1])
        a, b = arrets[i:i+2]
        if ligne is None or a not in stops or b not in stops:
            continue
        resultat = interpoler(trace, stops[a][1], stops[b][1], fraction, temps[i+1]-temps[i])
        if resultat is None:
            continue
        (lat, lon), methode = resultat
        bus.append(dict(
            trip_id=trip, date_service=str(date.date()), line_name=str(ligne.line_name),
            direction=ligne.direction, destination=ligne.destination_name,
            latitude=lat, longitude=lon, previous_stop=stops[a][0], next_stop=stops[b][0],
            troncon=(a,b), rang=i, progress=fraction, estimated_at=heure.isoformat(),
            status="estimated", method=methode, age_s=age, decalage_s=retard,
            appuis=n, nb_identifiants=nb_ids
        ))
    return bus
