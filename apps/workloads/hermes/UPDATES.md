# Mises à jour depuis Discord

Le briefing `software-updates` est réconcilié chaque jour à **07:46 Europe/Paris**,
avec un seul message permanent. Actualiser permet une collecte supplémentaire.
Les versions encore à appliquer restent visibles les jours suivants ; une nouvelle
collecte crée une nouvelle édition même si les versions n'ont pas changé.
Les collectes quotidiennes n'effectuent aucune mise à jour.

## Versions proposées et raisons d’exclusion

Le briefing et le bouton distinguent désormais :

| État | Sens |
| --- | --- |
| Patch/mineure à valider | Version stable plus récente dans la même majeure ; l’agent doit encore lire les prérequis. |
| Revue majeure requise | Changement de majeure, exclu de l’exécuteur automatique. |
| Déjà déclarée dans Git | Pin identique ; cela ne prouve pas qu’Argo l’a déployé. |
| Proposition dépassée | Pin Git déjà plus récent que la proposition. |
| Vérification indisponible | La recherche a échoué ; ne pas conclure que tout est à jour. |

Le bouton lit **tout le catalogue géré**, au SHA master courant, indépendamment
du sous-ensemble retenu par le modèle dans les cinq sujets du briefing. Il cherche
les tags de la majeure déclarée via l’API officielle GitHub matching-refs, les trie
numériquement, puis vérifie la release publiée (pas de draft/prérelease). Trois
tags candidats maximum sont vérifiés par composant, avec quatre lectures publiques
concurrentes au maximum. Une lecture indisponible ne rend jamais une version
éligible et n’empêche pas les autres composants vérifiés d’être proposés.
Les lectures de pins restent séquentielles, au même SHA immuable.

La veille fournit aussi une version éligible de la branche courante lorsqu’elle
diffère de la dernière annonce majeure. C’est important pour les monorepos : une
ancienne branche peut ne plus figurer parmi leurs trente dernières releases.
Le message permanent affiche un badge de politique calculé à partir de la source ;
les anciennes éditions sont aussi réaffichées avec une classification explicite.
Une version visible dans ce message n’est pas automatiquement autorisée à être
appliquée. Les règles mêmes-majeures et la sélection explicite restent inchangées.

Exemple vérifié pendant le diagnostic : kube-prometheus-stack 87.19.0 est déclaré
et Synced/Healthy ; 94.4.1 nécessite une revue majeure. La release publiée 87.21.0
est une proposition de la branche 87 éligible à la revue par l’agent. L’ancien
message « version déjà appliquée ou revue majeure nécessaire » était ambigu et
n’est plus utilisé. L’état réel de déploiement est contrôlé séparément après CI.

## Parcours propriétaire

1. Cliquer **Mettre à jour** sur le message actuel.
2. Sélectionner une à cinq dépendances parmi les versions éligibles du catalogue, recalculées depuis Git.
3. Vérifier la liste exacte des versions affichées et cliquer **Lancer la mise à jour**.
4. L'agent Hermes, avec le provider Codex OAuth existant, lit les instructions du
   dépôt et les release notes officielles. Un prérequis/migration non vérifiable
   doit bloquer le lancement et être expliqué dans le fil.
5. Le workflow dédié valide les pins, releases, rendus Helm/Kustomize et tests,
   puis publie un commit GitOps sans PR. Le bot suit ensuite les versions désirées
   et Synced/Healthy d'Argo, révision comparée/appliquée identique et stabilité
   sur plusieurs observations, avant d'afficher **Mises à jour vérifiées**.

Le lancement est réservé à l'ID propriétaire et au serveur configurés. La sélection
est immuable, limitée à cinq dépendances et une heure. Un changement de master
invalide le plan ; aucun rebase ou push forcé n'est permis. Un POST dont l'accusé
est perdu est retrouvé par le nom d'exécution unique, sans second dispatch.
La sélection est revérifiée avant publication, y compris après les tests.

Le périmètre initial couvre les pins de charts Traefik, cert-manager,
CloudNativePG, monitoring, Authentik et Bitwarden, en versions stables patch/minor.
Les versions majeures suivent la revue dédiée déjà requise par Renovate.
Kubernetes, Talos, Argo CD/bootstrap, images applicatives et Terraform restent
visibles dans la veille mais ne sont pas modifiés par cet exécuteur. Le modèle
ne reçoit ni shell, ni écriture libre, ni capacité de modifier un workflow.
Un succès Helm/Argo ne remplace pas des tests métier ou les prérequis de migration.
Le parcours ne crée pas de snapshot de base de données et ne force pas de rollback.

## Connexion GitHub nécessaire

Le bouton et le parcours de sélection fonctionnent sans credential pour ce dépôt public. L’écran signale alors explicitement la connexion à configurer. Le
lancement reste explicitement indisponible jusqu'à la configuration ci-dessous.
Aucun credential de l'opérateur, jeton GHCR ou OAuth Codex n'est réutilisé.

**Option recommandée : GitHub App dédiée**, installée uniquement sur
`bingops-com/labops`, avec permissions Repository **Actions: read/write**,
**Contents: read-only**, Metadata read-only. Aucun webhook ni callback OAuth n'est
nécessaire. Créer l'App dans les paramètres de l'organisation, désactiver son
webhook, générer sa clé privée et l'installer sur ce seul dépôt. Conserver la clé
PEM dans le projet Bitwarden existant ; App ID et installation ID sont des
identifiants publics. La clé reste dans le Secret Kubernetes, les tokens
installation à durée courte uniquement en mémoire. Le helper prépare les mappings
sans lire aucune valeur :

```sh
python3 apps/workloads/hermes/configure_updates.py \
  --private-key-id UUID_BITWARDEN_CLE_PRIVEE \
  --app-id APP_ID --installation-id INSTALLATION_ID
```

**Alternative : fine-grained PAT**, propriétaire `bingops-com`, seul dépôt labops,
Actions read/write et Contents read-only, avec expiration. Stocker le jeton dans
Bitwarden, puis :

```sh
python3 apps/workloads/hermes/configure_updates.py --token-id UUID_BITWARDEN_JETON
```

Ne transmettre dans la conversation que les UUID et identifiants publics. Le
helper ajoute `software-updates-secret.yaml`, les identifiants d'App éventuels et
une annotation de redémarrage. Relire, tester et livrer ces fichiers par GitOps ;
le Secret `hermes-github-updates` est consommé facultativement au démarrage.
À la rotation, mettre à jour le mapping/annotation et réconcilier Hermes. Après
reconstruction, restaurer Bitwarden avant cette connexion ; la révocation de
l'App/PAT désactive les lancements et les sélections/historiques restent sur le PVC.
Le bot n'a pas Contents write. Le workflow de confiance utilise son propre
`GITHUB_TOKEN` limité au job pour publier après toutes les vérifications.

[Permissions de dispatch](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
· [installation GitHub App](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app).

## Contrôles et récupération

La politique des fichiers/champs est `extension/update_catalog.py`, partagée avec
`update_executor.py`. Modifier ce catalogue et ses tests pour étendre le périmètre.
L'inventaire est régénéré dans le même commit. Le workflow exécute les validations
avant son push car les commits effectués avec `GITHUB_TOKEN` ne déclenchent pas
les workflows push ordinaires. Aucun accès Kubernetes en écriture n'est ajouté au
bot ou au runner ; Argo reste propriétaire du déploiement.

Les états et identifiants de job/run/message sont dans `software_updates` sur le
PVC sauvegardé. Une reprise retrouve le run par son nom exact. Un échec de tests
ne publie pas de pin ; un déploiement non vérifié au bout de 90 minutes est marqué
explicitement et nécessite investigation. Une nouvelle sélection est nécessaire
après expiration ou changement du dépôt. Les collisions Git sont refusées sans
écrasement. Une exécution interrompue n'autorise jamais un nouveau dispatch implicite.

Pour un test opérateur **sans publication**, lancer `software-update-agent.yml`
sur master avec `dry_run=true`, un `request_id` hexadécimal de 16 caractères et
un plan JSON contenant le SHA courant, `expires_at` (timestamp futur à moins d'une
heure), et `items` (`component`, `before`, `after`). Ce test prépare/rend les versions
sélectionnées sur le runner et ne pousse aucun commit. Une vraie mise à jour
nécessite un clic du propriétaire sur les versions sélectionnées ; installer ce
parcours ne constitue pas une autorisation de mettre à jour tout le cluster.

## Réception opérateur du 2 décembre 2026

Le workflow `46987429628` (`ba9e795002f94c6b`) a préparé/rendu la proposition
cert-manager v1.20.0 → v1.21.3 en mode dry-run sur le commit
`a11457160cf6b0e0c4615f5018f951fe57acf904`. Il a réussi sans publier de pin ni
mettre à jour le cluster. Une sélection éphémère avec acteur operator-acceptance
a confirmé une dépendance éligible et quatre versions hors périmètre/revue majeure,
sans faux clic, job natif, demande persistante ou événement Discord propriétaire.
Le bouton est ajouté au message existant `1577710782928650273`.

La vérification réelle a révélé une collision entre noms qualifiés de factories
(`register.<locals>.attach`) : Hermes déduplique par plugin et qualname sans module.
La factory de mises à jour porte désormais un nom unique ; le contrat natif
exerce le vrai `_wire_plugin_handlers` deux fois et vérifie les trois factories /
sept listeners, sans connexion Discord. Une factory enregistrée ne constitue pas,
à elle seule, une preuve de câblage effectif.

Le lancement réel par le propriétaire reste conditionné à la connexion GitHub
dédiée. Aucun credential n'a été créé/copié et aucune dépendance du cluster n'a
été mise à jour par la réception opérateur.
