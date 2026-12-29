"""Interface web : choisir une ligne de bus, suivre ses bus et voir les prochains passages.

python -m streamlit run interface/app.py
"""
import os

import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv

from Carte import carte
from confluent_kafka import KafkaException
from Horaires.requete_horaire import chercher_lignes
from Streaming import consumer
from Trafic import trafic

ACTUALISATION = 30  # secondes entre deux mises à jour automatiques
TOUTES = "Toutes les directions"


@st.cache_data
def couleur_ligne(route_id: str) -> str:
    return carte.charger_trace(route_id)[1]


@st.cache_data(ttl=ACTUALISATION - 5, show_spinner="Récupération des horaires...")
def charger_horaires(route_id: str) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    horaires = consumer.actualiser(route_id)
    return horaires, None if horaires.empty else horaires["collecte_at"].iloc[0]


@st.cache_data(show_spinner="Lecture des horaires prévus...")
def charger_prevus(route_id: str) -> pd.DataFrame:
    return trafic.extraire_horaires_prevus(route_id)


def afficher_trafic(horaires: pd.DataFrame, heure: pd.Timestamp, route_id: str) -> None:
    """Affiche la pastille d'état du trafic. L'explication apparaît au survol."""
    try:
        etat, detail = trafic.etat_trafic(horaires, charger_prevus(route_id), heure)
    except FileNotFoundError:  # fichiers GTFS non téléchargés
        etat, detail = trafic.INCONNU, []
    couleur, icone, texte = {
        trafic.FLUIDE: ("green", ":material/check_circle:", "Trafic normal"),
        trafic.PERTURBE: ("red", ":material/warning:", "Trafic perturbé"),
        trafic.INCONNU: ("gray", ":material/help:", "Trafic inconnu"),
    }[etat]
    aide = "Pas assez de données pour comparer."
    if etat != trafic.INCONNU:
        aide = "Comparaison avec l'attente moyenne théorique, pour une personne qui arrive à l'arrêt sans regarder les horaires."
    if etat == trafic.PERTURBE:
        pire = max(detail, key=lambda d: d["en_plus"])
        texte += (f" vers {pire['destination']} : environ {pire['en_plus']:.0f} min "
                  f"d'attente en plus (arrêt {pire['arret']})")
    st.badge(texte, icon=icone, color=couleur, help=aide)


# ---------- Affichage ----------
def choisir_ligne() -> tuple[str, str] | None:
    """Numéro du bus, puis réseau si plusieurs lignes ont ce numéro."""
    numero = st.text_input("Numéro du bus", placeholder="Ex : 4606", icon=":material/search:").strip().upper()
    if not numero:
        return None
    lignes = chercher_lignes(numero)
    if lignes.empty:
        st.error(f"Le bus {numero} n'existe pas.")
        return None
    if len(lignes) == 1:
        return numero, lignes["route_id"].iloc[0]

    noms = {ligne.route_id: f"{ligne.networkname} - {ligne.operatorname} ({ligne.route_id})"
            for ligne in lignes.itertuples()}
    route_id = st.selectbox("Réseau (plusieurs lignes ont ce numéro)", list(noms),
                            index=None, format_func=noms.get, placeholder="Choisissez le réseau")
    return (numero, route_id) if route_id else None


def afficher_accueil() -> None:
    st.title("Où est mon bus ?")
    st.write("Tapez un numéro de bus dans le menu de gauche pour commencer.")
    for colonne, (titre, texte) in zip(st.columns(3), [
        (":material/map: Suivre", "Les bus localisables, dans les deux sens."),
        (":material/filter_alt: Filtrer", "Une seule direction, un seul arrêt."),
        (":material/schedule: Attendre moins", "Les prochains passages, en minutes."),
    ]):
        with colonne.container(border=True):
            st.markdown(f"#### {titre}")
            st.write(texte)


def afficher_passages(horaires: pd.DataFrame, heure: pd.Timestamp, route_id: str) -> None:
    passages = carte.prochains_passages(horaires, heure)
    arret = st.selectbox("Mon arrêt", sorted(passages["stop_name"].unique()), index=None,
                         placeholder="Choisissez un arrêt", key=f"arret_{route_id}")
    if arret is None:
        st.caption("Choisissez l'arrêt où vous attendez pour voir les prochains bus.")
        return
    for p in passages[passages["stop_name"] == arret].head(5).itertuples():
        with st.container(border=True):
            attente, details = st.columns([2, 3], vertical_alignment="center")
            attente.markdown(f"#### {p.minutes:.0f}&nbsp;min" if p.minutes >= 1 else "#### <&nbsp;1&nbsp;min")
            details.markdown(f"**{p.destination_name}**  \nà {p.passage:%H:%M}")


@st.fragment(run_every=ACTUALISATION)
def afficher_ligne(numero: str, route_id: str) -> None:
    """Toute la partie droite de la page. Relancée automatiquement."""
    titre, filtre, bouton = st.columns([2, 3, 1], vertical_alignment="bottom")
    titre.markdown(f"<div style='border-left:10px solid {couleur_ligne(route_id)};padding-left:14px;"
                   f"font-size:2.2rem;font-weight:700;line-height:1.2;margin-bottom:1rem'>Bus {numero}</div>",
                   unsafe_allow_html=True)
    if bouton.button("Actualiser", icon=":material/refresh:", width="stretch"):
        charger_horaires.clear(route_id)

    try:
        horaires, collecte = charger_horaires(route_id)
    except requests.RequestException:
        st.error("PRIM ne répond pas. Nouvel essai automatique dans 30 secondes.")
        return
    except (KafkaException, RuntimeError, BufferError):
        st.error("Kafka indisponible. Vérifiez le service avec docker compose ps.")
        return
    except ValueError as erreur:
        st.error(str(erreur))
        return
    if horaires.empty:
        st.warning(f"Aucune prévision disponible pour le bus {numero} en ce moment.")
        return

    # Avant le filtre : l'état concerne toute la ligne, dans les deux sens.
    afficher_trafic(horaires, collecte, route_id)

    # Même ordre que dans carte.py, pour garder la même couleur quand on filtre une direction.
    # Certaines lignes (la 1 par ex) n'indiquent pas le sens, la destination le remplace.
    horaires = horaires.assign(direction=horaires["direction"].fillna(horaires["destination_name"]))
    sens = sorted(horaires["direction"].dropna().unique())
    directions = sorted(horaires["destination_name"].dropna().unique())
    direction = filtre.selectbox("Direction", [TOUTES, *directions], key=f"direction_{route_id}")
    toute_la_ligne = horaires
    if direction != TOUTES:
        horaires = horaires[horaires["destination_name"] == direction]

    heure = collecte
    # Les bus sont cherchés avec toutes les annonces, puis filtrés. Sinon les destinations
    # qui partagent un trajet seraient à nouveau séparées.
    bus = [b for b in carte.bus_en_route(toute_la_ligne, heure, route_id)
           if direction == TOUTES or b["destination"] == direction]
    m = carte.construire_carte(horaires, heure, route_id, bus, sens)

    c1, c2, c3 = st.columns(3)
    c1.metric("Positions estimées", len(bus), border=True)
    c2.metric("Arrêts annoncés", horaires["stop_name"].nunique(), border=True)
    c3.metric("Horaires mis à jour à", f"{collecte:%H:%M:%S}", border=True)
    if not bus:
        st.info("Aucune position estimable à cette heure.")

    gauche, droite = st.columns([2, 1], gap="medium")
    with gauche:
        st.iframe(m.get_root().render(), height=600)
    with droite:
        onglet_arret, onglet_bus = st.tabs(["Prochains passages", "Bus en route"])
        with onglet_arret:
            afficher_passages(horaires, heure, route_id)
        with onglet_bus:
            if not bus:
                st.caption("Aucune position disponible.")
            else:
                for b in bus:
                    with st.container(border=True):
                        st.markdown(f"**Vers {b['destination']}**  \n{b['previous_stop']} → {b['next_stop']}")


# ---------- Page ----------
load_dotenv(carte.ROOT / ".env")
st.set_page_config(page_title="Bus Tracking", page_icon="🚌", layout="wide")
st.markdown("<style>.block-container {padding-top: 3rem}</style>", unsafe_allow_html=True)

if not os.getenv("PRIM_API_KEY"):
    st.error("Jeton PRIM introuvable : vérifiez le fichier .env.")
    st.stop()

with st.sidebar:
    st.title("🚌 Bus Tracking")
    ligne = choisir_ligne()
    st.divider()
    st.caption(f"Mise à jour automatique toutes les {ACTUALISATION} secondes. "
               "Positions estimées à partir des horaires PRIM, pas de GPS.")

if ligne:
    afficher_ligne(*ligne)
else:
    afficher_accueil()
