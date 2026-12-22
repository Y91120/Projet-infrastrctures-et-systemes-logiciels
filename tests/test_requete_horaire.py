import pandas as pd
from Horaires import requete_horaire

"""
On teste les différents cas rencontrés lors de l'exploration des données
et de la généralisation de la collecte.
"""

def test_chercher_ligne_4606() :
    lignes = requete_horaire.chercher_lignes("4606")
    assert len(lignes) == 1
    assert lignes["route_id"].iloc[0] == "IDFM:C01567"


def test_chercher_ligne_702():
    # On vérifie que les deux lignes portant le numéro 702 sont retrouvées.
    lignes = requete_horaire.chercher_lignes("702")
    assert len(lignes)== 2
    assert set(lignes["route_id"]) == {"IDFM:C01426", "IDFM:C01549"}


def test_chercher_ligne_n63():
    # On vérifie que les numéros contenant des lettres sont aussi acceptés.
    lignes = requete_horaire.chercher_lignes("N63")
    assert len(lignes) == 1
    assert lignes["route_id"].iloc[0] == "IDFM:C01408"


def test_chercher_ligne_inexistante():
    lignes = requete_horaire.chercher_lignes("999999")
    assert lignes.empty


def test_identifier_ligne():
    line_ref, line_name = requete_horaire.identifier_ligne("C01567")
    assert line_ref == "STIF:Line::C01567:"
    assert line_name == "4606"


def test_collecte_vide(monkeypatch):
    # On simule une réponse PRIM ne contenant aucune course.
    data = {
        "Siri": {
            "ServiceDelivery": {
                "EstimatedTimetableDelivery": [{
                    "EstimatedJourneyVersionFrame": [{
                        "EstimatedVehicleJourney": []
                    }]
                }]
            }
        }
    }

    # On remplace temporairement la vraie requête API par notre réponse fictive.
    monkeypatch.setattr(
        requete_horaire,
        "requete_prim_ligne",
        lambda api_key , line_ref: data
    )

    df = requete_horaire.collecter(
        "jeton_test",
        pd.DataFrame(),
        "STIF:Line::C01567:",
        "4606"
    )

    assert df.empty