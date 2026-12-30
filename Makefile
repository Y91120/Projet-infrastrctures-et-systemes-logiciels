KUBECTL := kubectl
APP := bus-tracking

.PHONY: help deploy start stop restart status logs delete

help:
	@echo "make deploy   Appliquer les deux manifestes locaux"
	@echo "make start    Démarrer une instance"
	@echo "make stop     Arrêter les instances sans supprimer le déploiement"
	@echo "make restart  Redémarrer les instances actives avec la dernière image"
	@echo "make status   Afficher les ressources de l'application"
	@echo "make logs     Suivre les journaux de Streamlit"
	@echo "make delete   Supprimer le déploiement, le Service et l'Ingress"

deploy: kubernetes/app.yaml kubernetes/ingress.yaml
	$(KUBECTL) apply -f kubernetes/app.yaml -f kubernetes/ingress.yaml

start:
	$(KUBECTL) scale deployment/$(APP) --replicas=1
	$(KUBECTL) rollout status deployment/$(APP) --timeout=5m

stop:
	$(KUBECTL) scale deployment/$(APP) --replicas=0

restart:
	$(KUBECTL) rollout restart deployment/$(APP)
	$(KUBECTL) rollout status deployment/$(APP) --timeout=5m

status:
	$(KUBECTL) get deployment/$(APP) service/$(APP) ingress/$(APP)
	$(KUBECTL) get pods -l app=$(APP)

logs:
	$(KUBECTL) logs -f deployment/$(APP) --tail=100

delete:
	$(KUBECTL) delete deployment/$(APP) service/$(APP) ingress/$(APP) --ignore-not-found
