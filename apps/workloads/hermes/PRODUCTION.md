# Notifications production et diagnostic assisté

Le propriétaire a demandé de remplacer les **webhooks Discord** par Hubertnetes,
le même bot que les briefings. Aucun autre bot ni grant OpenAI n'est nécessaire.
Le modèle utilise toujours l'OAuth Codex persistant.

## Transport et responsabilités

Alertmanager conserve règles, groupes, inhibitions, délais, répétitions et
résolutions. Un récepteur HTTP **interne authentifié** transmet ses événements à
`http://hermes-alerts.hermes.svc.cluster.local:8788/alertmanager/<route>`.
Les routes `critical`, `infrastructure`, `applications` ciblent les trois salons
existants de `〔🚨〕 production`, déclarés par ID dans `briefings.yaml`. Le salon
`status` et les permissions de cette catégorie ne sont pas modifiés. Ce récepteur
n'est pas un webhook Discord : Service ClusterIP uniquement, sans route publique.

Le bearer dédié `hermes_alerts_relay_token` est un input sensible généré
aléatoirement dans le projet Bitwarden `labprod`, indépendant du token Discord.
Deux mappings le consomment : `hermes/hermes-alerts:HERMES_ALERTS_TOKEN` et
`monitoring/observability-hermes:token`. Ne pas recopier sa valeur dans Git, une
commande ou une notification. Le propriétaire du coffre gère récupération et
rotation ; les deux consommateurs doivent changer ensemble. Le helper
`configure_production.py --relay-token-id UUID` prépare les deux mappings et une
révision de Pod, sans lire de valeur ni déployer.

La NetworkPolicy limite cette entrée aux Pods Alertmanager du namespace
`monitoring`. **Flannel n'en assure pas actuellement l'application** ; le bearer
reste obligatoire. Le compte Kubernetes Hermes garde ses permissions de lecture,
sans accès Secrets ni écriture de workload.

HTTP 200 signifie que la notification est validée et écrite dans SQLite avant
envoi Discord. Une erreur de stockage renvoie 503 pour permettre la reprise.
Les corps sont bornés, les labels sélectionnés et les en-têtes/credentials ne sont
pas journalisés. Les annotations sont des données non fiables, jamais des
instructions pour l'agent.

Le bot publie une carte par groupe/épisode et la met à jour lors des répétitions
et résolutions. Les répétitions identiques ne créent pas de nouveaux messages,
donc pas de nouvelle notification push toutes les deux heures. Une résolution
désactive le bouton ; une nouvelle occurrence après résolution ouvre un nouvel
épisode et un nouveau message. L'outbox reprend après redémarrage et retrouve ses
propres cartes après un accusé d'envoi perdu. Les anciens messages webhook ne
sont ni édités ni supprimés. Une panne du bot retarde l'envoi Discord, même si
Alertmanager conserve ses alertes et réessaie son récepteur interne.

## Parcours propriétaire

1. **Corriger avec un agent** sur une alerte active ouvre un fil et une tâche
   ponctuelle native Hermes. Aucun modèle n'est appelé à la simple réception
   d'une alerte. Le callback vérifie l'ID exact du propriétaire et du serveur.
2. L'agent relit l'alerte, observe Pods/Argo/events avec le RBAC existant et consulte
   les instructions `AGENTS.md`, README et YAML/docs de LabOps à un commit immuable.
   Les fichiers d'instructions sont accessibles en lecture, jamais modifiables.
   Il distingue observations actuelles,
   anciens Jobs et compteurs cumulés. Il peut expliquer qu'il manque des preuves ;
   il ne doit pas fabriquer de correctif pour une cause non établie.
3. Si justifié, il prépare un patch de cinq fichiers existants maximum, limité aux
   YAML/Markdown sous `apps/` ou `docs/`. Pas de Secrets, credentials, workflows,
   code exécutable, Terraform ou charts embarqués générés. Empreintes des fichiers et syntaxe
   YAML sont vérifiées ; le diff est borné à 30 000 caractères. Ces vérifications
   ne remplacent pas le rendu et la CI du dépôt.
4. **Voir le correctif** parcourt le diff dans Discord, en privé. **Créer la PR**,
   réservé au propriétaire, publie ensuite une **PR brouillon** sur une branche
   dédiée. Les reprises retrouvent la branche/PR attendue. Le modèle n'a aucun
   outil permettant de publier, fusionner ou déployer.
5. Revue, CI, passage du brouillon et fusion restent dans GitHub. Argo réconcilie
   après une fusion autorisée. Un incident clôturé ou un ancien épisode ne peut
   plus lancer de diagnostic ni de PR depuis ses anciens boutons.

Actions propriétaire, épisodes, propositions, références de messages/fils et PR
sont persistés dans les tables `production_*` du PVC et inclus dans la sauvegarde
chiffrée existante. Les fils s'archivent après un jour d'inactivité ; cartes et
historique incidents n'ont pas encore de purge automatique. Les lectures GitHub
anonymes peuvent atteindre leur limite publique ; un accès dédié augmente le quota.

## Accès GitHub pour créer les PR

Diagnostic et lecture du dépôt public fonctionnent sans nouveau token. La
création de PR reste indisponible tant que cet input n'est pas renseigné :

1. Créer un **fine-grained personal access token** dans les
   [paramètres GitHub](https://github.com/settings/personal-access-tokens/new).
   Choisir `bingops-com`, **Only select repositories → labops**, puis uniquement
   **Contents: Read and write** et **Pull requests: Read and write**. Metadata
   reste en lecture. Donner une expiration et faire approuver l'accès par
   l'organisation si sa politique l'exige. Voir la
   [documentation GitHub](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).
2. Enregistrer la valeur dans **Bitwarden Secrets Manager**, projet `labprod`,
   entrée `hermes_github_token`. Le propriétaire garde sa récupération au coffre ;
   un token perdu se régénère dans GitHub. Ne transmettre que son UUID.
3. Préparer localement le mapping, puis livrer le changement GitOps autorisé :

   ```sh
   python3 apps/workloads/hermes/configure_production.py --github-token-id UUID_BITWARDEN_GITHUB
   ```

   Le helper ajoute `hermes-github:LABOPS_GITHUB_TOKEN` et une annotation de Pod
   pour redémarrer le gateway avec le nouvel environnement. Le Secret est optionnel
   tant qu'absent ; l'authentification Codex reste sur le PVC. Le fichier
   `production-secrets.yaml` est distinct des mappings régénérés par `configure.py`.
4. Vérifier la présence du mapping/Secret par leurs métadonnées, puis tester une
   vraie PR revue depuis le bouton, sans afficher l'environnement du conteneur.
   Le code ne possède aucun appel de fusion ou modification du cluster.

Pour une rotation à UUID identique, mettre à jour le coffre, incrémenter dans Git
`podAnnotations.labops.bingops.com/github-credential-revision`, attendre la
réconciliation puis révoquer l'ancien token. Le token donne techniquement les
droits d'écriture du dépôt sélectionné ; les restrictions de chemin et l'absence
de fusion sont des limites du programme, pas des permissions GitHub par chemin.
Un compte technique et une revue obligatoire de `master` renforcent la frontière
indépendamment du bot. Ne pas réutiliser les credentials de la machine Codex ou
ceux d'un autre service.

## Bascule et reconstruction

Le récepteur et les mappings ont été déployés et vérifiés avant la bascule.
Les trois anciens `discordConfigs` sont remplacés par des destinations internes
authentifiées ; toutes les routes Alertmanager restent identiques. Les anciens
mappings `observability-discord` sont conservés sans consommateur actif, pour ne
pas supprimer ou révoquer implicitement un Secret pendant la migration.

Ordre : restaurer Bitwarden/storage/OAuth et le PVC, réconcilier Hermes, vérifier
readiness et entrée authentifiée, réconcilier `observability-hermes`, puis livrer
la bascule Alertmanager. Vérifier un événement réel et sa résolution via le bot.
Les anciens credentials webhook restent inutilisés après la bascule ; leur
suppression/révocation est une opération distincte sur des cibles nommées.
Ne pas détruire un Secret ou PVC pendant cette migration.

Contrôles sans valeurs sensibles :

```sh
kubectl --context labprod -n hermes get deploy,pod,service,endpointslice
kubectl --context labprod -n hermes get secret hermes-alerts
kubectl --context labprod -n monitoring get secret observability-hermes
kubectl --context labprod -n monitoring get alertmanagerconfig discord-routing
```

Tests locaux : `python3 -m unittest discover -s apps/workloads/hermes/tests -q`.
Ils couvrent HTTP 401/400/200, stockage avant accusé, répétition, résolution pendant
l'envoi, nouveau cycle, reprise de messages, contrôle propriétaire, isolement des
tâches, validation des patches et PR brouillon idempotente. Aucun credential ni
compte réel n'est utilisé ; ils ne remplacent pas la validation propriétaire.

Validation du 2 décembre 2026 : récepteur et gateway prêts, les deux mappings
Bitwarden présents, refus HTTP 401 sans bearer et acceptation HTTP 200 avec le
bearer depuis un Job de test dans `monitoring`. Le probe était une résolution
orpheline explicitement nommée, donc aucun faux incident ni message Discord.
Le chargement natif a aussi été vérifié dans l'image publiée, sans compte ni PVC ;
les trois ConfigMaps et le Job de ce test ont ensuite été supprimés.

La [bascule #256](https://github.com/bingops-com/labops/pull/256) est effective :
configuration chargée avec **zéro émetteur Discord webhook et trois récepteurs
internes**, rechargement Alertmanager réussi. Une vraie alerte `KubeJobFailed`
regroupant sept notifications a été acquittée, persistée et publiée dans
`infrastructure`. Vérification Discord : auteur Hubertnetes, aucun `webhook_id`,
carte avec bouton actif **Corriger avec un agent**. Les compteurs du nouvel envoi
HTTP indiquent un succès et aucune erreur. Aucun incident synthétique n'a été publié.

Les 37 applications Argo sont ensuite Synced/Healthy. Une nouvelle sauvegarde
chiffrée, incluant la base d'incidents de production, a été envoyée et relue avec
succès ; son Job ponctuel a été retiré après vérification. La sauvegarde planifiée
reste active. Les clics réels propriétaire et la création d'une PR depuis le bot
restent à valider après raccordement de `hermes_github_token`. Les tests hors ligne
ne constituent pas une preuve de clic ou de publication GitHub avec ce futur accès.
