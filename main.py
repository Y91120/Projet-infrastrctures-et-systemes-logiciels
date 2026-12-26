"""Lance la collecte PRIM et la mise à jour de la carte via Kafka."""

from threading import Thread

from Streaming.consumer import consommer
from Streaming.producer import produire

LIGNE = 4606

if __name__ == "__main__":
    producteur = Thread(target=produire, args=(LIGNE,), daemon=True)
    producteur.start()
    consommer(producteur)
