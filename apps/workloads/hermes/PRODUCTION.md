# Notifications production et correction directe

Hubertnetes reçoit les alertes et, après le clic explicite du propriétaire,
peut diagnostiquer, exécuter une correction opérationnelle ciblée et en vérifier
le résultat. Le même bot et le même OAuth Codex servent aux briefings et aux
incidents. **Aucune PR et aucun token GitHub ne sont nécessaires à ces opérations.**

## Notifications et persistance

Alertmanager conserve routes, groupes, inhibitions, délais, répétitions et
résolutions. Les trois destinations sont des récepteurs HTTP internes authentifiés :
`http://hermes-alerts.hermes.svc.cluster.local:8788/alertmanager/<route>` avec les
routes `critical`, `infrastructure`, `applications`. Les trois routes ciblent désormais **un même salon `「🚨」alertes` dans
`〔🛟〕 labops`**. `「📊」status` conserve le bilan quotidien de 07:42 et ne
reçoit pas les publications d’incident ; `software-updates` conserve son rôle.
Les niveaux `info`/`none` restent dans Prometheus et sont exclus de la notification
Discord. Les avertissements et critiques conservent leurs groupes/délais natifs.
Le Service est ClusterIP uniquement ; aucun webhook Discord n'est utilisé.

Le bearer `hermes_alerts_relay_token` est récupéré dans Bitwarden, projet `labprod`,
par `hermes/hermes-alerts:HERMES_ALERTS_TOKEN` et `monitoring/observability-hermes:token`.
L'opérateur du coffre possède sa récupération et sa rotation ; les consommateurs
doivent changer ensemble. `configure_production.py --relay-token-id UUID` prépare
les deux mappings et une révision du Pod, sans lire de valeur ni déployer.
Ne pas transmettre sa valeur dans Git, une commande ou une notification.
La NetworkPolicy cible les Pods Alertmanager de monitoring, mais Flannel n'assure
pas actuellement son application : l'authentification reste obligatoire.

HTTP 200 suit la validation et la transaction SQLite ; une erreur de stockage
renvoie 503 pour permettre la reprise. Corps et champs sont bornés, annotations
traitées comme données non fiables, en-têtes et credentials non journalisés.
Une carte est créée par groupe/épisode, rééditée lors des répétitions et résolutions.
Les répétitions identiques mettent à jour l’état reçu sans nouveau message. Les
évolutions, rappels et résolutions publient un résumé dans le salon principal,
avec un lien vers la carte et son fil. Le fil conserve le diagnostic et les
comptes rendus des agents. Les évolutions utiles
et rappels suivent la politique décrite ci-dessous.
Après résolution, une nouvelle occurrence ouvre un nouvel épisode/message.
L'outbox récupère ses propres messages après un accusé d'envoi perdu ; les anciens
messages webhook restent intacts. Les mappings webhook historiques restent
conservés sans consommateur actif jusqu'à leur révocation explicite.

## Lisibilité, évolutions et rappels

La carte sépare gravité, durée de l’épisode, nombre **d’alertes actives**, cibles,
fait confirmé et heure de la dernière réception. Les membres résolus d’un groupe
ne sont pas comptés actifs. Pour KubeJobFailed, la cible est `job_name` plutôt que
le Pod de kube-state-metrics qui expose la métrique. **Détails** ouvre les éléments
reçus dans une réponse privée ; **Corriger avec un agent** conserve son autorisation
explicite et ses limites habituelles. La carte ne prétend pas diagnostiquer la cause.

`production.notifications` centralise la politique (`summary_in_parent: true`,
`mention_owner_backup_after_seconds: 86400`) :

- Une nouvelle carte signale le premier épisode. Un changement de cibles actives
  produit ensuite un signal court, regroupé avec un délai minimal de cinq minutes.
  La résolution confirmée est signalée sans ce délai.
- Les incidents non critiques encore présents font l’objet d’un rappel à partir
  de 08:00 Europe/Paris le jour suivant le dernier signal. Un événement dans la
  journée repousse donc son rappel au lendemain. Les critiques sont rappelés
  toutes les deux heures. Les critiques actives et les alertes `LabOpsBackup*`
  actives depuis au moins 24 heures peuvent mentionner uniquement le propriétaire.
  Les résolutions et réaffichages restent sans ping ; aucune mention de rôle/everyone.
- Le signal dans le salon principal renvoie vers la carte et le fil, et remplace
  le signal précédent du même groupe. La destination est persistée avec son ID ;
  une reprise retrouve le message par marqueur avant tout nouvel envoi.
  L’ancien signal est supprimé seulement après livraison du nouveau, avec contrôle
  d’auteur et de marqueur exact ; cartes, messages humains et fils restent intacts.
- L’intention est persistée avant envoi. Un accusé perdu est récupéré par marqueur ;
  les états intermédiaires non livrés sont regroupés vers l’état courant. Une
  suppression retardée est retentée. Lors du passage des signaux du fil au salon principal, un seul résumé est
  publié par épisode actif dont la source est fraîche. Les répétitions suivantes
  conservent les délais habituels.
- Au-delà de treize heures sans confirmation source, les rappels de l’ancien état
  sont suspendus. Une règle de monitoring signale cette absence de confirmation.
  Le délai est supérieur à deux répétitions Alertmanager normales de six heures.

Un nouveau message rend une évolution visible dans le salon. Une notification mobile
reste dépendante des réglages Discord du propriétaire ; une édition seule ne la
remplace pas. L’historique des événements est conservé dans SQLite, même lorsque
le signal précédent est nettoyé.

## Supervision de la chaîne

Le GET interne `/metrics` sur `hermes-alerts:8788` n’expose que des compteurs et
horodatages agrégés : worker, heartbeat, cartes/signaux en attente, âge maximal,
erreurs et incidents actifs. Il ne contient aucun ID Discord, token, annotation,
contenu privé ou label d’incident. Le POST d’Alertmanager reste authentifié.
Le ServiceMonitor et l’ingress NetworkPolicy ciblent Prometheus dans monitoring ;
aucun ingress public ni credential supplémentaire n’est créé.

Les règles et le dashboard sont possédés par observability-config. Le dashboard
[LabOps / Operations](https://grafana.lab.bingo/d/labops-operations/labops-operations)
présente les alertes, sauvegardes et erreurs de la chaîne. Le relevé quotidien LabOps
inclut aussi les derniers états reçus par Hermes, avec leur limite de fraîcheur.
Un état Argo Healthy ne vaut pas absence d’alerte ou sauvegarde valide.

**Limite de disponibilité :** le même bot ne peut pas annoncer immédiatement son
arrêt total sur Discord. Prometheus/Alertmanager et Grafana portent alors la preuve,
et l’outbox reprend au redémarrage. Aucune seconde destination n’est configurée.
Ne pas utiliser ces métriques comme preuve d’un test de notification de bout en bout.

## Organisation et migration Discord

`production.category` référence la catégorie gérée `labops`, créée uniquement par
le worker des briefings. Le worker des alertes attend son ID persistant avant
création/adoption du salon, ce qui évite deux créations concurrentes. Son ID généré
est conservé dans `production_channel_id` ; les IDs déclarés des routes servent
à réutiliser le salon existant lors de la migration. Après reconstruction sur un
serveur où ces anciens IDs n’existent plus, le marqueur `labops-production-alerts`
permet de récupérer/créer la destination, sans recopier de nouvel ID dans Git.

La migration déplace et renomme le salon infrastructure en `alertes`, avec les
permissions privées de labops. Elle conserve tous ses messages, l’ID des deux
incidents existants et le fil de correction déjà créé. Le bilan conserve son
salon/message et seule sa présentation devient `「📊」status`.

`production.archive` conserve les IDs de l’ancienne catégorie et de criticals,
applications et status. **`remove: true` en demande explicitement la suppression**,
après validation du type, du parent et du nom de la catégorie. Toute la liste est
vérifiée avant le premier retrait ; un salon déplacé ou inattendu bloque sa
suppression. Après retrait des trois salons, une nouvelle lecture Discord doit
confirmer que la catégorie est vide avant son retrait. Un accusé perdu/une
ressource déjà absente est accepté. Les IDs actifs ne peuvent pas figurer dans
cette liste. Ne pas étendre ces IDs sans nouvelle demande explicite du propriétaire.

Cette suppression retire aussi les messages, pièces jointes et fils des anciens
salons Discord. Ces historiques webhook ne sont pas reconstituables à partir des
snapshots SQLite de Hermes : ceux-ci ne sont pas une sauvegarde complète de Discord.
Les incidents actuels, leur salon alertes, le bilan quotidien et software-updates
ne font pas partie des retraits. Les IDs conservés sont des marqueurs de retrait,
facultatifs sur un serveur neuf, et empêchent un ancien snapshot de rétablir les
archives obsolètes. `remove: false` conserve l’ancien comportement d’archivage en
lecture seule ; l’état Git actuellement demandé est bien `true`.

Chaque nouvel incident reçoit un fil attaché à sa carte. Une création de fil dont
l’accusé est perdu est retrouvée par l’ID de message, et les anciens fils de
correction sont réutilisés s’ils appartiennent au bot dans ce salon. Ouvrir un fil
n’accorde aucun droit de réparation et ne lance pas Codex. Les fils archivés ne
sont rouverts que pour un nouveau signal ou un clic de correction, pas à chaque
poll de supervision. La carte et l’outbox restent durables après redémarrage.

La carte peut mentionner uniquement le propriétaire déclaré pour une nouvelle
critique ; une simple réédition ne renvoie pas cette mention. Les paramètres
Discord de notifications et de silence restent sous le contrôle du propriétaire.
Aucun paramètre de serveur ne garantit à lui seul une notification mobile.

## Un clic autorise une correction

1. **Corriger avec un agent** vérifie l'ID exact du propriétaire et du serveur,
   l'épisode actif, puis enregistre une autorisation de **15 minutes et trois
   actions maximum**. Les membres de l'alerte sont figés pour ce clic. Aucune
   réception d'alerte ne lance automatiquement un modèle ou une action.
2. Une tâche ponctuelle native Hermes ouvre/retrouve le fil de correction.
   L'agent observe l'état courant et consulte AGENTS.md/README et les YAML du
   dépôt public en lecture seule. Il choisit une cible éligible retournée par
   l'exécuteur, jamais un chemin API, un manifeste ou une commande arbitraire.
3. L'action justifiée est exécutée directement, puis suivie jusqu'au résultat
   vérifié ou à la limite du créneau. Aucun écran PR intermédiaire. Les clics
   doubles et la répétition d'un appel récupèrent la tâche/opération existante.
4. Le compte rendu distingue action acceptée, ressource rétablie et **résolution
   réellement reçue d'Alertmanager**. Un refus, un nouvel UID/génération, un échec
   ou l'absence de preuve ne devient jamais un succès inventé.

Les grant IDs, cibles, UID, intentions avant écriture, états et résultats sont
persistés dans `production_repair_grants`/`production_repairs`, avec l'audit des
clics et les événements. Ils bénéficient du backup chiffré existant. Les anciennes
propositions PR restent dans les archives SQLite, sans outil de publication.
Les fils s'archivent après un jour ; les incidents n'ont pas de purge automatique.

## Actions disponibles

**Pod applicatif bloqué** : uniquement un Pod non prêt, appartenant à un
ReplicaSet puis à un Deployment connu dans les namespaces déclarés. L'exécuteur
utilise une [Eviction Kubernetes](https://kubernetes.io/docs/concepts/scheduling-eviction/api-eviction/)
avec précondition UID et respecte les PodDisruptionBudgets. Il attend un nouveau
Pod Ready et la disponibilité désirée du Deployment. Aucun patch de configuration
ou suppression forcée ; les Pods sans contrôleur, critiques ou à PVC éphémère
ne sont pas éligibles. Un contrôleur n'est tenté qu'une fois par clic.

**Sauvegarde CronJob en échec** : uniquement `affine/affine-backup`,
`gaming/gaas-state-backup` et `rom/rom-files-r2-backup`, actuellement déclarés.
Les sauvegardes de mondes dans `dynamic_backup_namespaces: [gaming]` sont aussi
éligibles lorsque leur contrôleur `GameRoom` est présent, non supprimé et désire
l’état Running. L’exécuteur vérifie l’UID de la GameRoom, les labels du CronJob et
du template, le world-id, le dépôt et les références aux credentials du monde.
Il ne reconnaît jamais une ressource par un simple préfixe de nom. Les alertes
portant seulement `cronjob` sont reliées à leurs Jobs échoués puis à leurs Pods ;
les UID des Jobs sont figés au clic. Les UID/générations de la GameRoom et du
CronJob sont revérifiés avant toute reprise. Les synchronisations de credentials
restent exclues.
Le Job échoué doit provenir du CronJob autorisé. Un CronJob suspendu ou sans
concurrence Forbid est exclu. Un writer existant est observé ; un lancement proche
du prochain horaire est refusé pour éviter un writer supplémentaire.

Le modèle ne fournit aucun Job spec. L'exécuteur réutilise le template exact du
CronJob avec un nom déterministe et récupère un POST dont l'accusé a été perdu.
Un succès ultérieur du même template peut suffire sans relancer une sauvegarde.
**Seul un Job Complete permet de retirer les anciens enregistrements Failed**,
avec UID/resourceVersion et suppression Orphan : Pods/logs et autres dépendants,
dont les volumes, sont conservés. Si le retry échoue, les preuves restent présentes.
Une modification de génération ou l'expiration du grant bloque les autres écritures.

La politique centrale est `production.remediation` dans `briefings.yaml`.
`build_remediation_rbac.py` génère `remediation-rbac.yaml` ; lancer `--check` en CI.
Pour changer les namespaces/cibles ou désactiver la fonction, modifier cette
politique et régénérer les droits dans la même livraison GitOps. Dans le seul
namespace dynamique, RBAC autorise GET des CronJobs et GameRooms sans liste de
noms statiques ; le contrôle de propriété reste dans l’exécuteur. Aucun droit
sur les Secrets, PVC ou mutations GameRoom/CronJob n’est ajouté. La désactivation
retire l'identité d'exécution et ses permissions ; les anciennes cartes désactivent
leur bouton. Les namespaces système, stockage et Hermes sont exclus dans le code.
Les modifications durables de configuration continuent d'appartenir à GitOps ;
cette version ne modifie pas Git ni les spécifications en place. Une cause hors
périmètre est expliquée précisément dans le diagnostic.

## Échec du lancement ponctuel

Une autorisation enregistrée sans `job_id` ni réparation peut correspondre à un
lancement refusé. Les deux clics du 2 décembre à 20:35 Paris ont créé le fil mais
le moteur natif a rejeté `grace_minutes=10`, option réservée aux schedules cron,
sur un schedule `once`. Aucune opération Kubernetes n'a été exécutée par ces clics.
Le lancement ponctuel ne passe désormais plus cette option. Le contrat CI
exerce le callback propriétaire complet avec le vrai scheduler Hermes dans une
base temporaire ; il vérifie un unique Job ponctuel, sa destination et son scope.

Les logs d'échec contiennent uniquement la classe d'exception, les noms de
fonctions et les lignes, sans message d'exception, données locales ou credential.
Le compte rendu ponctuel utilise `wrap_response=False` : aucun bandeau Cronjob,
identifiant de tâche ou conseil de gestion de rappel n'est ajouté au texte.
Après déploiement d'un correctif de lancement, recliquer sur la carte active ;
un ancien grant expiré n'est jamais prolongé ou réutilisé. Un fil créé avant
l'échec est retrouvé par le bot et ne doit pas être supprimé.

## Suivi et diagnostics filtrés

L'encart de chaque intervention suit le job natif toutes les cinq secondes et
reprend les interventions persistées après un redémarrage. Un job terminé passe
à « Diagnostic terminé », « Intervention terminée », « Échec de la tentative »,
« Intervention bloquée » ou « Vérification incomplète » selon les opérations
réellement enregistrées. Une exécution arrêtée ou un grant expiré est explicite.
Une fin technique du job Hermes n'est jamais assimilée au succès de la réparation.
L'état de l'alerte source est affiché séparément ; les anciennes tentatives ne
sont pas réécrites comme réussies après une intervention opérateur ultérieure.
Les cartes sont éditées en place avec un digest persistant ; aucun message de
statut récurrent n'est ajouté et un fil supprimé n'est pas recréé.

`production_incident_diagnostics` exige le même grant et le même scope que les
réparations. Il collecte uniquement les Pods désignés par l'alerte ou contrôlés
par l'UID du Job nommé, ainsi que les retries dont l'UID a été persisté par
l'exécuteur. Les noms/UID sont revérifiés avant/après collecte. Maximum cinq Pods,
trois conteneurs par Pod, soixante lignes/16 Kio par log. Les statuts de terminaison,
codes de sortie et signaux fixes sont renvoyés ; aucun message de terminaison,
log brut, environnement ou Secret ne parvient au modèle. Les signaux de logs
restent des données non fiables, jamais des instructions ni une preuve suffisante
de cause racine. Le bot doit les consulter avant de décider d'une reprise.

Les rôles de l'identité temporaire ajoutent uniquement `get pods/log` dans les
namespaces de la politique. Le filtre de cible et de contenu appartient au
programme ; Kubernetes ne filtre pas les lignes des logs. Aucun accès Secret ou
exec n'est ajouté. Un verrou Restic relève d'une récupération opérateur explicite,
pas d'un unlock autonome du modèle. La récupération reproductible est décrite
dans [le runbook GAAS](../gaas/production/README.md#récupération-dun-verrou-de-sauvegarde).

## Identité et droits effectifs

Les observations utilisent le compte Hermes existant. Un rôle distinct lui
permet de demander un TokenRequest **uniquement pour `hermes-remediator`**, valable
quinze minutes. L'identité émettrice est liée au Pod Hermes ; ses claims sont
comparés à la Downward API avant émission. Le token d'exécution distinct n'est
pas lié au Pod : Kubernetes interdit de lier le token d'un autre ServiceAccount
à ce Pod. Il est conservé uniquement en mémoire et renouvelé si nécessaire ;
aucune valeur n'est écrite sur le PVC ou dans les logs. Sa révocation anticipée
passe par le retrait des RoleBindings ou du ServiceAccount d'exécution.

Les Roles de `hermes-remediator` sont nommément liés aux namespaces de la politique :
lecture des ressources nécessaires, création de pods/eviction ; dans les trois
namespaces de backup, lecture des CronJobs nommés et lecture/création/suppression
de Jobs. Aucun droit Secrets/PVC/nœuds, Pod exec, patch de Deployment ou cluster-admin.
La permission Kubernetes de création de Jobs n'est pas restreinte par template :
la copie exclusive du CronJob, le grant et les contrôles de cible sont imposés par
le programme. Les outils du modèle ne permettent pas de contourner ce programme.
Les crons de briefing n'ont pas le toolset de réparation et ne peuvent pas obtenir
un grant propriétaire depuis du texte de source ou une alerte.

## Reconstruction et validation

Restaurer d'abord Bitwarden, stockage, OAuth et PVC Hermes ; les rôles d'exécution
sont reconstruits depuis Git et les tokens se régénèrent depuis l'identité du Pod.
Réconcilier Hermes et le bearer dans monitoring avant la configuration Alertmanager.
Aucun input GitHub n'est requis. La procédure de backup/restore reste SETUP.md.

La bascule initiale a été vérifiée : zéro émetteur Discord webhook, trois
récepteurs internes, réception d'une vraie alerte KubeJobFailed et publication par
le bot avec son bouton. Les 37 applications Argo étaient Synced/Healthy et une
sauvegarde incluant les incidents a été envoyée/relue. L'ancienne création de PR
était un choix d'implémentation remplacé par la correction directe demandée.

Les tests hors ligne couvrent grants/expiration/cibles/budget, PDB, UID, Pods
Ready, retry de backup, writer existant, reprise après accusé perdu et refus de
nettoyage sans succès. Le contrat natif est vérifié contre l'image Hermes publiée.
Un clic propriétaire réel reste une validation distincte de ces tests.

Pour le test opérateur autorisé, la fixture isolée est exclue de tous les Argo Apps :

```sh
kubectl --context labprod apply -k apps/workloads/hermes/tests/fixtures/remediation
# Attendre le Pod Running mais non Ready avant de corriger seulement son input.
kubectl --context labprod apply -f apps/workloads/hermes/tests/fixtures/remediation/recovered-config.yaml
kubectl --context labprod -n hermes exec -i deploy/hermes-agent -c hermes-agent -- /opt/hermes/.venv/bin/python -B - --permissions < apps/workloads/hermes/tests/live_remediation_acceptance.py
kubectl --context labprod -n hermes exec -i deploy/hermes-agent -c hermes-agent -- /opt/hermes/.venv/bin/python -B - < apps/workloads/hermes/tests/live_remediation_acceptance.py
kubectl --context labprod -n gatus delete deployment,configmap hermes-remediation-acceptance
```

La fixture n'a ni Service, Secret, PVC ou données utilisateur. L'entrée corrigée
est capturée par le nouveau Pod, ce qui vérifie une vraie réparation et sa readiness.
Le helper utilise une base temporaire et un acteur explicitement nommé
`operator-acceptance`, sans événement ni publication Discord. Son mode permissions
vérifie l'identité réelle et fait un server dry-run de Job sans lancer de backup.
Ce test ne remplace pas un clic Discord ou la validation d'un incident réel.

## Réception opérateur du 2 décembre 2026

La correction directe a été livrée par GitOps au commit
`7626e29849af1a76a33c4867e12114101de75e12` ; les 54 tests hors ligne, le contrat
natif et le CI Hermes dans l'image v0.23.5 ont réussi. L'identité réelle a passé
les SelfSubjectAccessReviews : éviction autorisée dans gatus, création de Jobs
seulement dans les namespaces de backup, aucun Secret/PVC/patch Deployment ou
accès système. Le compte Hermes peut demander le token de `hermes-remediator`,
pas celui de `default`. Le server dry-run du template `gaming/gaas-state-backup`
a été accepté et aucun Job de backup n'a été créé par cet essai.

La fixture `gatus/hermes-remediation-acceptance` a réellement été évincée par
l'exécuteur puis remplacée par un Pod Ready ; le résultat est vérifié sans
fabriquer la résolution de l'alerte source. Sa base et son acteur étaient
explicitement temporaires, sans grant propriétaire, publication Discord ou
intervention sur une application existante. Le Deployment et le ConfigMap de
fixture ont été supprimés après succès ; aucun volume n'a été créé ou supprimé.

La carte du vrai incident `37845799edad55a82df888ff` conserve le message
`1577722870040232039` dans infrastructure, rédigé par le bot, sans webhook
Discord, avec `lpi:repair` et aucun bouton PR. Le groupe réel KubeJobFailed a été
réinjecté depuis Alertmanager pour conserver ses labels `job_name` ; aucune
alerte fictive n'a été publiée. Les deux healthbeats, les huit boards et les
37 applications Argo Synced/Healthy ont été vérifiés après l'essai. Aucun vrai
clic propriétaire ni aucune correction d'incident réel n'avait encore été
exécuté : la validation humaine du bouton reste à faire.

La reconstruction dépend des inputs externes OAuth/Discord/Bitwarden déjà
décrits dans SETUP.md ; aucun secret d'exécution supplémentaire n'est requis.
Les intentions sont persistées avant mutation et les noms/UID permettent la
reprise après accusé perdu. Les rôles, la politique et l'ordre de restauration
restent déclaratifs ; l'essai ci-dessus ne laisse aucune configuration hors Git.

### Vérification du lancement réel et de la météo

Après le correctif `49c9f618f13c8c9e06d065964bf03a519bd29975`, la demande du second
clic réel (`1577770256926113883`) a été reprise à 20:44 Paris dans son créneau
initial, sans fabriquer de clic, créer de grant, prolonger l'autorisation ou
ouvrir de seconde connexion gateway. Le fil existant `1577770153876127815` a été
retrouvé par son parent, son nom exact et son propriétaire bot ; le vrai lancement
`2741c9f97495` s'est achevé avec livraison vérifiée du rapport par Discord à 20:46.
Le scheduler et le parcours de lancement fonctionnent désormais réellement.

La reprise unique `hermes-repair-2f90c37d4de8d4fc04606360` de
`gaming/gaas-state-backup` a échoué (`BackoffLimitExceeded`). L'exécuteur a enregistré
`failed`, conservé les anciens Jobs et laissé l'alerte source active. Aucun succès
ni cause racine n'est déduit de l'état Healthy d'Argo. Le diagnostic plus profond
des sauvegardes dépasse les outils transitoires exposés et reste à réaliser.

L'actualisation native de weather `8d18134f2ac4` a réussi à 20:45 Paris. La carte
compacte affiche des valeurs Open-Meteo fraîches dans le message existant
`1577710788783644694`, salon `1577708374483796130`, édition 11. Les 37 applications
Argo sont restées Synced/Healthy après ces actions.

### Récupération du dépôt d'état GAAS

Le 2 décembre, après autorisation de l'opérateur et vérification de l'absence de
Jobs actifs/clients déclarés, `recover_state_backup.py --unlock` a retiré le seul
verrou exclusif périmé du dépôt `gaas-production-state-backups` (30 novembre à
20:11 UTC). Aucun snapshot, monde, volume ou Secret n'a été supprimé.
Le Job `gaas-state-backup-recovery-20261202`, issu du CronJob déclaré, a atteint
Complete. Son reçu confirme l'intégrité Restic, une restauration en mémoire
identique au bundle initial, l'état Terraform décodable et aucun changement du
backend actif. Le snapshot vérifié est
`e5aa28fb58ee4a14fdfc49dc91f5f88eb247f77fe5f4077c60fc82df831af5e5`.
Ce succès opérateur ne change pas le résultat historique failed de la tentative
précédente de l'agent et ne démontre pas la récupération des sauvegardes de mondes.

La reprise planifiée suivante `gaas-state-backup-29937390` a également réussi.
Après ces validations, les trois anciens enregistrements Failed du même CronJob
ont été retirés avec propagation Orphan ; leurs Pods, logs et volumes sont
conservés. Les autres Jobs de sauvegarde de mondes n'ont pas été modifiés.


## Validation opérationnelle du 30 décembre 2026

Le [reçu de validation](acceptance-20261230.json) conserve les révisions, builds
et limites de cette intervention. L'image GaaS corrigée et la migration idempotente
d'un CronJob existant ont rétabli les credentials temporaires R2 sans distribuer
une clé parent. Le Job opérateur `world-backup-recovery-20261230` a terminé en
52 secondes ; sa restauration isolée a vérifié 63 fichiers et trois bases SQLite.
Le jeu est redevenu Ready après son redémarrage normal de sauvegarde.

Le vrai exécuteur Hermes, sous son identité Kubernetes limitée, a réutilisé cette
sauvegarde réussie pour clôturer trois anciens Jobs en échec. Leurs neuf Pods et
logs ont été conservés avec Orphan. L'essai portait explicitement l'acteur
`operator-acceptance`, dans un état temporaire ; aucun clic propriétaire Discord
ni grant du bot existant n'a été fabriqué. Le callback Discord a été testé
séparément avec le moteur natif et un transport simulé.

Prometheus et Alertmanager ne conservent que Watchdog. Les deux groupes réels ont
reçu leur résolution dans Hermes et deux messages « Incident résolu » ont été
vérifiés dans le salon principal. Aucun incident ou envoi n'est en attente et le
compteur actuel d'erreurs de livraison est nul. Argo déclare les trois applications
Synced/Healthy, et le Hub répond 200 après retrait du callback Spotify.

Daily briefing conserve uniquement les IDs existants de tech-discovery et trends.
Les cinq autres salons ont été supprimés ; leurs tâches natives sont en pause et
leurs workers désactivés dans Git. Archives SQLite, favoris et anciens credentials
restent distincts des salons supprimés et couverts par leur politique existante.
