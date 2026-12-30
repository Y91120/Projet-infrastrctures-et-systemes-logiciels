# Déployer Bus Tracking sur SSP Cloud

## 1. Publier l’image depuis le PC

Créer un dépôt public `bus-tracking` sur Docker Hub. À la racine du projet, remplacer `votre-compte` par son propriétaire.

```sh
docker login
docker build -t votre-compte/bus-tracking:latest .
docker push votre-compte/bus-tracking:latest
```

## 2. Configurer SSP Cloud

Dans le [Datalab](https://datalab.sspcloud.fr/), lancer **VSCode Python** avec le rôle **edit**. Copier le `Makefile` et le dossier `kubernetes/` dans `~/work`. Dans le terminal Bash du service, exécuter les commandes suivantes.

```bash
cd ~/work
cp -n kubernetes/app.yaml.example kubernetes/app.yaml
cp -n kubernetes/ingress.yaml.example kubernetes/ingress.yaml
```

- Dans `app.yaml`, remplacer `votre-compte` par le compte Docker Hub.
- Dans `ingress.yaml`, remplacer les deux occurrences de `bus-demo.lab.sspcloud.fr` par le nom d’hôte choisi, sans `https://`.

Créer le Secret PRIM une seule fois. Saisir la clé à l’invite.

```bash
read -rsp "Clé PRIM : " PRIM_API_KEY
echo
printf '%s' "${PRIM_API_KEY:?Clé manquante}" | kubectl create secret generic bus-tracking-prim \
  --from-file=PRIM_API_KEY=/dev/stdin
unset PRIM_API_KEY
```

## 3. Déployer

```bash
make deploy
make status
```

Quand le Pod affiche `1/1 Running`, ouvrir en HTTPS l’adresse de `ingress.yaml`.

Pour mettre à jour l’application, republier l’image (étape 1), puis lancer `make restart` sur SSP Cloud. Utiliser `make stop` pour l’arrêter, `make start` pour la relancer et `make logs` pour consulter les journaux.
