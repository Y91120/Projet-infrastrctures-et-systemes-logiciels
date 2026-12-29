"""État du trafic d'une ligne : comparaison de l'attente à l'arrêt annoncée par PRIM
à celle prévue par le GTFS.

Pour chaque sens et chaque arrêt, sur les 90 prochaines minutes, on calcule l'attente moyenne
d'une personne qui arrive sans regarder les horaires :
    attente = somme des intervalles² / (2 x somme des intervalles)
Le premier intervalle va de maintenant au premier passage (côté annoncé comme côté prévu).
PRIM n'annonce parfois les bus que 20 ou 30 minutes à l'avance. Pour chaque sens, on compare
les deux côtés sur cette même durée.
La ligne est "perturbée" si, à au moins un arrêt, l'attente annoncée dépasse l'attente prévue
de plus de SEUIL minutes.

PRIM n'annonce souvent chaque bus que pour ses quelques prochains arrêts, donc on prolonge
chaque bus aux arrêts suivants avec les temps de trajet du GTFS (retard supposé constant).

"""
from pathlib import Path

import pandas as pd

GTFS = Path(__file__).resolve().parent.parent / "gtfs"
FENETRE = pd.Timedelta(minutes=90)
SEUIL = 2.0          # minutes d'attente en plus à partir desquelles on signale

FLUIDE, PERTURBE, INCONNU = "fluide", "perturbé", "indisponible"


def extraire_horaires_prevus(route_id: str, gtfs: Path = GTFS) -> pd.DataFrame:
    """On extrait les passages théoriques d'une ligne du GTFS (offre de transport prévue).

    stop_times.parquet contient toutes les lignes, on ne charge que les colonnes
    et les courses utiles.
    """
    courses = pd.read_csv(gtfs / "trips.txt", dtype=str,
                          usecols=["route_id", "service_id", "trip_id", "direction_id"])
    courses = courses[courses["route_id"] == route_id]
    passages = pd.read_parquet(
        gtfs / "stop_times.parquet",
        columns=["trip_id", "departure_time", "stop_id", "stop_sequence"],
        filters=[("trip_id", "in", list(courses["trip_id"]))],
    )

    # Le dernier arrêt d'une course est une arrivée, pas un départ donc on l'écarte.
    rang = passages["stop_sequence"]
    passages = passages[rang < rang.groupby(passages["trip_id"]).transform("max")]
    passages = passages.dropna(subset=["departure_time"])
    return passages.merge(courses, on="trip_id")[
        ["trip_id", "stop_sequence", "service_id", "direction_id", "stop_id", "departure_time"]]


def services_actifs(jour: pd.Timestamp, gtfs: Path = GTFS) -> set[str]:
    """On sélectionne les services qui circulent ce jour-là (calendar.txt puis les exceptions)."""
    date = jour.strftime("%Y%m%d")
    calendar = pd.read_csv(gtfs / "calendar.txt", dtype=str)
    colonne = jour.day_name().lower()
    actifs = set(calendar.loc[(calendar[colonne] == "1") & (calendar["start_date"] <= date)
                         & (calendar["end_date"] >= date), "service_id"])
    exceptions = pd.read_csv(gtfs / "calendar_dates.txt", dtype=str)
    exceptions = exceptions[exceptions["date"] == date]
    actifs |= set(exceptions.loc[exceptions["exception_type"] == "1", "service_id"])
    actifs -= set(exceptions.loc[exceptions["exception_type"] == "2", "service_id"])
    return actifs


def passages_prevus(prevus: pd.DataFrame, heure: pd.Timestamp, gtfs: Path = GTFS) -> pd.DataFrame:
    """On récupère les passages théoriques à partir de ``heure`` dans les 90 prochaines minutes."""
    jours = []
    # Attention le GTFS note "25:10:00" pour un bus de nuit qui passe à 1h10.
    for decalage in (1, 0): # 1 = hier, 0 = aujourd'hui
        jour = heure.normalize() - pd.DateOffset(days=decalage)
        du_jour = prevus[prevus["service_id"].isin(services_actifs(jour, gtfs))]
        jours.append(du_jour.assign(passage=jour + pd.to_timedelta(du_jour["departure_time"])))
    tous = pd.concat(jours)
    tous = tous[(tous["passage"] >= heure) & (tous["passage"] <= heure + FENETRE)]
    return tous.drop_duplicates(subset=["direction_id", "stop_id", "passage"])


def attente_moyenne(passages: pd.DataFrame, heure: pd.Timestamp) -> pd.Series:
    """Calcul de l'attente moyenne en minutes à chaque arrêt."""
    def calcul(heures: pd.Series) -> float:
        instants = pd.Series([heure, *heures.sort_values()])
        h = instants.diff().dt.total_seconds().dropna() / 60
        return float((h ** 2).sum() / (2 * h.sum())) if h.sum() > 0 else float("nan")

    return passages.groupby("stop_id")["passage"].apply(calcul)


def prolonger(annonces: pd.DataFrame, modeles: pd.DataFrame) -> pd.DataFrame:
    """Ajoute à chaque bus annoncé les arrêts situés après le dernier arrêt annoncé.

    Pour chaque bus, on choisit une course prévue (même sens) qui passe par ce dernier arrêt :
    celle qui partage le plus d'arrêts avec l'annonce, puis la plus proche en heure.
    On ajoute ensuite ses temps de trajet à l'heure annoncée.

    On ne cherche pas à savoir de quelle course prévue il s'agit réellement, car souvent
    une course n'est annoncée que pour les quelques prochains arrêts, donc on détecterait à tort
    des trafics perturbés.
    """
    if modeles.empty:
        return annonces
    modeles = modeles.assign(secondes=pd.to_timedelta(modeles["departure_time"]).dt.total_seconds())
    ajouts = []
    for _, bus in annonces.dropna(subset=["stop_id"]).groupby("journey_id"):
        dernier = bus.loc[bus["passage"].idxmax()]
        ici = modeles[modeles["stop_id"] == dernier["stop_id"]]
        if ici.empty:
            continue
        heure = dernier["passage"]
        du_jour = heure.hour * 3600 + heure.minute * 60 + heure.second
        communs = modeles[modeles["stop_id"].isin(set(bus["stop_id"]))].groupby("trip_id").size()
        ecart = (ici["secondes"] - du_jour) % 86400
        choix = ici.assign(communs=ici["trip_id"].map(communs),
                           ecart=ecart.where(ecart <= 43200, 86400 - ecart)
                           ).sort_values(["communs", "ecart"], ascending=[False, True]).iloc[0]
        suite = modeles[(modeles["trip_id"] == choix["trip_id"])
                        & (modeles["stop_sequence"] > choix["stop_sequence"])
                        & ~modeles["stop_id"].isin(set(bus["stop_id"]))]
        passages = heure + pd.to_timedelta(suite["secondes"] - choix["secondes"], unit="s")
        if suite.empty:  # le bus est annoncé jusqu'au bout
            continue
        ajouts.append(pd.DataFrame({"journey_id": dernier["journey_id"],
                                    "stop_id": suite["stop_id"].values,
                                    "passage": passages.values}))
    if not ajouts:
        return annonces
    ajouts = pd.concat(ajouts)
    ajouts["passage"] = pd.to_datetime(ajouts["passage"], utc=True).dt.tz_convert("Europe/Paris")
    return pd.concat([annonces[ajouts.columns], ajouts], ignore_index=True)


def etat_trafic(horaires: pd.DataFrame, prevus: pd.DataFrame, heure: pd.Timestamp,
                gtfs: Path = GTFS) -> tuple[str, list[dict]]:
    """Compare les horaires annoncés par PRIM aux passages prévus du GTFS.

    Returns:
        (état de la ligne, pire arrêt de chaque sens : destination, arret, prevu, annonce, en_plus)
    """
    theorie = passages_prevus(prevus, heure, gtfs)
    annonces = horaires.assign(
        passage=horaires["expected_departure"].fillna(horaires["expected_arrival"]),
        stop_id="IDFM:" + horaires["stop_id"].astype("string"),
        # Certaines lignes (la 1 par exemple) n'indiquent pas le sens,
        # on doit le remplacer par la destination.
        direction=horaires["direction"].fillna(horaires["destination_name"]),
    )
    annonces = annonces[(annonces["passage"] >= heure) & (annonces["passage"] <= heure + FENETRE)]
    # Les courses prévues aujourd'hui servent de modèle pour les temps de trajet.
    du_jour = prevus[prevus["service_id"].isin(services_actifs(heure.normalize(), gtfs))]
    # Les noms des arrêts ajoutés sont repris de ce que PRIM annonce.
    nom_arret = horaires.assign(cle="IDFM:" + horaires["stop_id"].astype("string")) \
        .dropna(subset=["stop_name"]).drop_duplicates("cle").set_index("cle")["stop_name"]

    detail = []
    for _, sens in annonces.groupby("direction"):
        # PRIM et le GTFS ne nomment pas les sens pareil,
        # on prend celui qui partage le plus d'arrêts de départ avec ce que PRIM annonce.
        arrets = set(sens["stop_id"].dropna())
        communs = {d: len(arrets & set(g["stop_id"])) for d, g in theorie.groupby("direction_id")}
        if not communs or max(communs.values()) == 0:
            continue
        meme_sens = theorie[theorie["direction_id"] == max(communs, key=communs.get)]
        destinations = sens["destination_name"].mode()
        destination = destinations.iloc[0] if not destinations.empty else "destination inconnue"
        complet = prolonger(sens, du_jour[du_jour["direction_id"] == max(communs, key=communs.get)])
        # Durée couverte par PRIM : on écarte les 10 % d'annonces les plus lointaines, isolées.
        horizon = heure + (sens["passage"] - heure).quantile(0.9)
        complet = complet[complet["passage"] <= horizon]
        meme_sens = meme_sens[meme_sens["passage"] <= horizon]
        compare = pd.concat({"prevu": attente_moyenne(meme_sens, heure),
                             "annonce": attente_moyenne(complet, heure)}, axis=1).dropna()
        if compare.empty:
            continue
        en_plus = compare["annonce"] - compare["prevu"]
        pire = en_plus.idxmax()
        detail.append({
            "destination": destination,
            "arret": nom_arret.get(pire, pire),
            "prevu": float(compare.loc[pire, "prevu"]),
            "annonce": float(compare.loc[pire, "annonce"]),
            "en_plus": float(en_plus[pire]),
        })

    if any(d["en_plus"] > SEUIL for d in detail):
        return PERTURBE, detail
    # "Fluide" seulement si tous les sens annoncés ont pu être vérifiés.
    if detail and len(detail) == annonces["direction"].nunique():
        return FLUIDE, detail
    return INCONNU, detail
