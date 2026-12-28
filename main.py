"""Suivi sans Streamlit. Exemple : python main.py 4606"""

import argparse
from time import sleep

import requests
from confluent_kafka import KafkaException

from Carte.carte import generer_carte
from Streaming.consumer import actualiser
from Streaming.producer import choisir_ligne


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ligne", nargs="?", help="Numéro de bus ou identifiant IDFM")
    args = parser.parse_args()
    route_id = choisir_ligne(args.ligne or input("Quelle ligne de bus souhaites-tu suivre ? "))
    while True:
        try:
            generer_carte(actualiser(route_id))
        except (requests.RequestException, KafkaException, RuntimeError, BufferError) as erreur:
            print("Collecte impossible", erreur)
            generer_carte(None)
        sleep(30)


if __name__ == "__main__":
    try:
        main()
    except ValueError as erreur:
        raise SystemExit(str(erreur))
    except KeyboardInterrupt:
        print("Fin du suivi")
