"""Vérifications à la jonction entre la collecte, la carte et Streamlit."""

from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
from confluent_kafka import TopicPartition
from streamlit.testing.v1 import AppTest

from Carte import carte
from Streaming import consumer, producer
from Trafic import trafic

HEURE = pd.Timestamp("2026-12-24 18:00", tz="Europe/Paris")
ROUTE = "IDFM:C01567"


@pytest.fixture
def horaires(monkeypatch):
    # Parcours théorique avec les mêmes faux arrêts que les annonces.
    courses = pd.DataFrame([
        dict(trip_id=trip, service_id="test", stop_id="IDFM:" + code, stop_name=nom,
             stop_lat=lat, stop_lon=lon, stop_sequence=i, arrivee=64800 + i * 180, depart=64800 + i * 180)
        for trip, arrets in [("aller", [("012", "Plaine des Sports", 48.710339, 2.155688),
                                        ("345", "Orme des Merisiers", 48.711871, 2.149778)]),
                             ("retour", [("345", "Orme des Merisiers", 48.711871, 2.149778),
                                         ("012", "Plaine des Sports", 48.710339, 2.155688)])]
        for i, (code, nom, lat, lon) in enumerate(arrets)
    ])
    monkeypatch.setattr(carte, "charger_courses", lambda route: courses)

    lignes = []
    for jid, sens, destination, decalage in [
        ("A", "Aller", "Christ de Saclay", -1),
        ("B", "Retour", "Massy", -1),
        ("C", "Aller", "Christ de Saclay", 10),
        ("D", "Retour", "Massy", 10),
    ]:
        arrets = [("012", "Plaine des Sports", 48.710339, 2.155688),
                  ("345", "Orme des Merisiers", 48.711871, 2.149778)]
        if sens == "Retour":
            arrets.reverse()
        for i, (code, nom, lat, lon) in enumerate(arrets):
            passage = HEURE + pd.Timedelta(minutes=decalage + i * 3)
            lignes.append(dict(journey_id=jid, direction=sens, destination_name=destination,
                               line_ref="STIF:Line::C01567:", line_name="4606", stop_id=code,
                               stop_name=nom, stop_lat=lat, stop_lon=lon, collecte_at=HEURE,
                               recorded_at=HEURE, expected_arrival=passage, expected_departure=passage))
    return pd.DataFrame(lignes)


def test_deux_bus_et_un_depart_futur(horaires):
    bus = carte.bus_en_route(horaires, HEURE, ROUTE)
    assert [b["destination"] for b in bus] == ["Christ de Saclay", "Massy"]
    html = carte.construire_carte(horaires, HEURE, ROUTE, bus, ["Aller", "Retour"]).get_root().render()
    assert html.count("L.marker(") == 2
    assert "vers Christ de Saclay" in html and "vers Massy" in html
    assert "17:59" not in html and "18:02" in html


def test_pas_de_simulation(horaires, monkeypatch, tmp_path):
    monkeypatch.setattr(carte, "CARTE", tmp_path / "carte.html")
    carte.generer_carte(horaires[horaires.journey_id == "C"])
    html = carte.CARTE.read_text(encoding="utf-8")
    assert "L.marker(" not in html and "Aucune position estimable" in html
    carte.generer_carte(pd.DataFrame())
    assert "18:10" not in carte.CARTE.read_text(encoding="utf-8")


def test_attente_a_quai(horaires):
    horaires.loc[0, "expected_departure"] = HEURE + pd.Timedelta(seconds=30)
    assert carte.prochains_passages(horaires, HEURE).iloc[0].minutes == 0


def test_ligne_ambigue():
    with pytest.raises(ValueError, match="C01426"):
        producer.choisir_ligne("702")


def test_pas_de_message_si_prim_vide(monkeypatch):
    monkeypatch.setattr(consumer, "produire", lambda route: None)
    assert consumer.actualiser(ROUTE).empty


def test_envoi_non_confirme(horaires):
    with pytest.raises(RuntimeError, match="non confirmé"):
        producer.publier(Mock(), horaires)


def test_autre_ligne_refusee(horaires, monkeypatch, tmp_path):
    monkeypatch.setattr(consumer, "DOSSIER", tmp_path)
    message = Mock()
    message.value.return_value = horaires.to_json(orient="records", date_format="iso").encode()
    with pytest.raises(ValueError, match="ligne demandée"):
        consumer.traiter_message(message, route_id="IDFM:C01083")
    assert not list(tmp_path.iterdir())


def test_offset_inattendu(monkeypatch):
    client = Mock()
    monkeypatch.setattr(consumer, "Consumer", lambda config: client)
    message = client.poll.return_value
    message.error.return_value = None
    message.topic.return_value = producer.TOPIC
    message.partition.return_value = 0
    message.offset.return_value = 7
    with pytest.raises(RuntimeError, match="expiré"):
        consumer.consommer(TopicPartition(producer.TOPIC, 0, 6), ROUTE)
    client.close.assert_called_once()


def test_interface_et_filtre(horaires, monkeypatch, tmp_path):
    monkeypatch.setenv("PRIM_API_KEY", "test")
    appel = Mock(return_value=horaires)
    monkeypatch.setattr(consumer, "actualiser", appel)
    monkeypatch.setattr(trafic, "extraire_horaires_prevus", lambda route: pd.DataFrame())
    indicateur = Mock(return_value=(trafic.INCONNU, []))
    monkeypatch.setattr(trafic, "etat_trafic", indicateur)
    monkeypatch.setattr(carte, "CARTE", tmp_path / "carte.html")
    chemin = Path(__file__).resolve().parents[1] / "interface/app.py"
    app = AppTest.from_file(str(chemin), default_timeout=30).run()
    app.text_input[0].set_value("4606").run()
    assert not app.exception and app.metric[0].value == "2"
    app.selectbox[0].select("Massy").run()
    assert not app.exception and app.metric[0].value == "1"
    assert len(indicateur.call_args.args[0]) == len(horaires)
    assert indicateur.call_args.args[2] == HEURE
    appel.assert_called_once_with(ROUTE)
    app.text_input[0].set_value("702").run()
    assert not app.exception and len(app.selectbox[0].options) == 2
    assert not carte.CARTE.exists()


def test_couleurs_sans_sens(horaires, monkeypatch, tmp_path):
    monkeypatch.setattr(carte, "CARTE", tmp_path / "carte.html")
    horaires["direction"] = None
    carte.generer_carte(horaires)
    html = carte.CARTE.read_text(encoding="utf-8")
    assert '"markerColor": "blue"' in html and '"markerColor": "red"' in html

