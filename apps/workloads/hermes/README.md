# Hermes Agent — Discord Daily Briefing

Assistant personnel pour `labprod`, piloté par Git, avec un seul bot Discord et
le fournisseur natif `openai-codex` de Hermes. **Un réplica est déployé, avec OAuth
approuvé et sauvegarde quotidienne active.** Huit briefings ont été générés et
publiés, une restauration R2 a été vérifiée sur un volume distinct et les alertes
de production passent par le bot. La section « État des preuves » de SETUP.md
distingue ces vérifications des clics propriétaire encore à effectuer.

Les notifications de `「🚨」alertes` et leur bouton de diagnostic/correctif utilisent
le même bot. Après le clic du propriétaire, l'agent peut exécuter des réparations
opérationnelles ciblées et les vérifier, sans étape PR ni token GitHub.
Le périmètre et les droits sont décrits dans [PRODUCTION.md](PRODUCTION.md).

Le modèle initial `gpt-6-sol` suit le défaut Codex de Hermes `v0.23.5`.
Vérifier sa disponibilité avec le compte après l'approbation, puis conserver
tout changement de modèle dans les valeurs Git.

La procédure propriétaire est [SETUP.md](SETUP.md). Elle contient tous les
prérequis externes et la liste de validation à terminer après configuration.

## Architecture et responsabilités

```text
LabOps master → Argo CD hermes-labprod → Kustomize --enable-helm
  ├─ chart communautaire hermes-agent 1.29.2
  │   └─ image officielle nousresearch/hermes-agent:v0.23.5
  │       ├─ OAuth Codex → auth.json persistant
  │       ├─ gateway Discord natif → un seul bot / une seule connexion
  │       ├─ cron natif → sept briefings agent, musique et rappels sans modèle
  │       └─ plugin LabOps → sources, embeds, boutons et préférences
  ├─ ConfigMaps avec empreinte → code et configuration → redémarrage déclaratif
  ├─ PVC hermes-agent /opt/data → configuration, mémoire, sessions, skills, SQLite
  ├─ observateur Kubernetes → lecture seule, sans accès aux Secrets
  ├─ correcteur après clic → token temporaire en mémoire, rôles bornés par namespace et audit
  └─ sauvegarde quotidienne → snapshot SQLite → rclone crypt → R2
```

Argo possède tout le cycle de déploiement. Ne pas installer une seconde release
Helm, lancer un autre bot avec le même token ni utiliser une commande de scale
pour modifier durablement le nombre de répliques. Le Deployment utilise
`Recreate`, un seul writer et un PVC `local-path` de 5 Gio. `local-path` est
local au nœud : la persistance d'un Pod ne remplace pas une sauvegarde externe.
Le PVC peut rester Pending tant qu'aucun Pod ne le consomme.

Le chart est communautaire, maintenu par [jyje](https://github.com/jyje/hermes-agent-helm),
et l'image est publiée par Nous Research. Le code de l'extension a été vérifié
contre la source Hermes `v0.23.5`, commit
`a428f5344f777ccafe389c79d5b09384abef1437`. Réexaminer ce contrat avant de
changer la version de Hermes. Le SHA-256 du chart `1.29.2` vérifié est
`f9c098f131fe11cec5b3eb413b8a4c62d358f439930e24c6fd210f97f9c3a2c8`.

## Configuration centrale

[`clusters/labprod/briefings.yaml`](clusters/labprod/briefings.yaml) est la source
unique pour les salons, instructions, sources et horaires. Aucun ID de message
ou salon créé par le bot n'a besoin d'être recopié dans Git : ils sont conservés
dans SQLite et récupérés après redémarrage. `configure.py` ne demande que les
IDs Discord et les UUID Bitwarden, jamais les valeurs des secrets.

Les salons personnels restent dans **〔📰〕 daily briefing**. Les deux salons
propres au dépôt, `status`, `alertes` et `software-updates`, sont dans
**〔🛟〕 labops**. `discord.categories` déclare les catégories supplémentaires ;
le champ `category` d'un salon référence leur clé. Sans ce champ, le salon utilise
`discord.category`. Changer cette affectation déplace le salon existant entre
catégories gérées, sans recréer son ID, ses messages, ses fils ou ses favoris.
Le bot refuse de récupérer un salon placé dans une catégorie extérieure.

Dans `〔🛟〕 labops`, `「📊」status` porte le bilan quotidien de 07:42,
`「🚨」alertes` reçoit les incidents en temps réel et `「📦」software-updates`
reste consacré aux versions et mises à jour. `labops-status` reste la clé interne
du bilan, pour conserver sa carte, son historique et ses références. Les trois
routes Alertmanager partagent une destination unique ; ce regroupement conserve
l’ID du salon infrastructure, ses messages et ses fils de correction. L’ancienne catégorie
production/archives et ses trois anciens salons sont retirés à la demande du
propriétaire. `production.archive.remove: true` conserve les IDs exacts de retrait
pour éviter leur réapparition après restauration ; les historiques Discord de
ces anciens salons sont supprimés. Les salons et fils actifs restent conservés.
Le [runbook des alertes](PRODUCTION.md) possède cette migration idempotente.

| Salon Discord | Heure Europe/Paris | Sources par défaut |
| --- | --- | --- |
| `「🌤️」weather` | 07:30 | Open-Meteo, Antibes, quatre jours |
| `「🔥」trends` | 07:34 | Radar IA, DevOps et Crypto : actualité, tendance émergente ou piste à explorer ; signaux suivis chaque heure |
| `「📊」status` | 07:42 | API Kubernetes et Applications Argo, en lecture seule |
| `「📦」software-updates` | 07:46 | Releases stables des composants déclarés dans Git |
| `「🇸🇬」singapore-jobs` | 07:50 | Recherche publique MyCareersFuture |
| `「💡」app-ideas` | 07:56 | Ask HN, Show HN et demandes GitHub · cinq apps à coder pour son usage personnel |
| `「🎧」music-discovery` | 07:57 | Catalogues des artistes des playlists personnelles, hors titres déjà possédés |
| `「🔭」tech-discovery` | 07:58 | Recherche GitHub de projets self-hosted récents |

Le salon unique **trends** remplace ai-news et devops-news. CKA training est retiré.
Les trois suppressions explicites sont déclarées par ID dans
`discord.retired_channels` ; le bot vérifie leur catégorie et leur marqueur avant
suppression, sans effacer les archives SQLite ni les favoris. Les anciens crons
sont mis en pause. [Sélection éditoriale, sources et limites](TRENDS.md).

La sélection musicale est déclarée séparément dans `music_briefing` pour garder
les données Spotify hors du contexte modèle des sept autres briefings. Son cron
natif `no_agent` prépare cinq titres vérifiés et son worker édite une seule carte.
Le filtrage relit intégralement les playlists personnelles avant chaque sélection,
y compris manuelle. [Fonctionnement, boutons et récupération](MUSIC.md).

Le planificateur natif gère l'heure d'été/hiver. Les occurrences manquées
pendant une interruption ne sont pas rejouées en rafale. `Refresh` demande une
exécution supplémentaire sans décaler le prochain horaire ; cooldown de cinq
minutes par salon. Les tâches sont exécutées en série pour borner la concurrence
et les ressources du Pod. Ajouter un salon consiste à ajouter sa clé DNS courte,
`title`, `instructions`, `schedule` et ses sources dans ce fichier. `enabled:
false` ou le retrait de la clé met seulement son cron en pause : aucun salon ni
contenu Discord existant n'est supprimé automatiquement.

Le nom visible est personnalisable par `discord_name` (1–100 caractères,
émojis et séparateurs acceptés). La clé interne du salon reste stable pour
les crons, l'historique et les favoris. Sans ce champ, la clé sert à la création
et le bot conserve ensuite un nom modifié manuellement. Avec ce champ, Git
possède le nom visible et le réconcilie au démarrage. `discord.category`
définit le nom visible de la catégorie. La convention a été relevée en lecture
seule le 2 décembre 2026 sur le serveur configuré : `〔🚨〕 production` pour
une catégorie, `「⚙️」infrastructure` et `「📦」applications` pour des salons.
Les noms configurés utilisent donc `〔émoji〕 nom en minuscules` pour la
catégorie et `「émoji」nom-en-minuscules` pour les salons.

L'inventaire des versions est dérivé des pins de Git, pas d'une supposition sur
les versions réellement déployées. Le briefing distingue patch/mineure à valider,
revue majeure, version déjà déclarée et proposition dépassée. Le bouton recalcule
les versions éligibles sur tout le catalogue géré, y compris les branches que les
releases récentes d’un monorepo ne montrent plus. [Détails et connexion GitHub](UPDATES.md). Après une modification de ces pins :

```sh
python3 apps/workloads/hermes/build_inventory.py
```

Les types de sources sont `feeds`, `repositories`, `weather`, `cluster`, `jobs`,
`inventory`, `discovery`, `exercises`. Les appels publics sont bornés et leurs
échecs sont rapportés au modèle. Ils ne nécessitent aucune clé API OpenAI ni
service de recherche payant. Une panne ou limitation HTTP doit apparaître dans
le briefing, jamais être transformée en annonce inventée. L'API publique de
MyCareersFuture est une dépendance externe sans garantie de stabilité ; ni
éligibilité au travail ni sponsoring ne sont déduits d'une annonce.

Pour Singapour, `jobs.require_explicit_sponsorship: true` limite la sélection
aux annonces contenant une mention positive explicite de sponsoring. Les
mentions négatives et restrictions aux citoyens/PR ou à un pass déjà détenu sont
écartées. Une aide à la relocation seule ne suffit pas. Ce filtre textuel prudent
peut manquer des offres : la veille n'est pas exhaustive. Une preuve citée reste
à confirmer avec l'employeur et ne constitue pas une décision d'éligibilité MOM.
Les [candidatures MyCareersFuture exigent Singpass et sont réservées aux citoyens/PR](https://static.mycareersfuture.gov.sg/docs/mycareersfuture_sg_user_faqs.pdf) ;
les annonces publiques servent de source et le candidat doit retrouver le poste
sur le site carrière employeur. Ne pas inventer d'URL de candidature.
Un [employeur peut demander un Employment Pass pour un candidat encore à l'étranger](https://www.mom.gov.sg/passes-and-permits/employment-pass/apply-for-a-pass).

## Utilisation dans Discord

Le plugin crée les deux catégories et leurs neuf salons privés pour
le propriétaire et le bot. Les administrateurs du serveur conservent leurs
privilèges Discord habituels. Les callbacks vérifient explicitement l'ID du
serveur et l'ID du propriétaire, même si les permissions du serveur changent.

Un seul message permanent par salon présente le briefing courant avec ses
sources. Le message principal affiche un titre court, trois informations à la
une au maximum, le nombre de sujets supplémentaires et une barre de quatre
actions : Discuter, Actualiser, Historique, Favoris. Tous les sujets sont dans
le menu, qui ouvre une fiche privée avec les sept actions détaillées.
La météo présente les chiffres collectés, les trois jours suivants et un conseil ;
LabOps affiche les compteurs complets de Pods, applications Argo et événements.
Les compteurs cumulés et Jobs échoués ne sont pas assimilés à un incident actif.
La collecte agrège les grands inventaires sans tronquer le JSON ni perdre Argo
et les événements après une longue liste de Pods.

Les champs `heading`, `layout` (`weather`, `infrastructure`, `exercise`, liste
par défaut), `color`, `empty_title` et `empty_message` personnalisent la
présentation. Un déploiement réaffiche les éditions existantes sur leurs mêmes
messages, sans appel au modèle ni nouveau briefing. Les éditions masquées
personnellement restent masquées. Les anciennes signatures et boutons restent
reconnus après une mise à jour.

| Action | Résultat |
| --- | --- |
| Détails | Détails conservés de la source et lien, pour l'information sélectionnée. |
| Enregistrer | Favori persistant, y compris les détails collectés, sans expiration. |
| Ignorer | Ignore l'information pour les sélections futures, sans effacer l'archive. |
| Plus / Moins | Ajuste un score par sujet, utilisé dans le tri et le contexte du modèle. |
| Actualiser | Demande une nouvelle exécution native pour ce salon. |
| Discuter | Ouvre ou retrouve un fil associé à cette édition ; mentionner Hermes avec sa question y continue une vraie session native. |
| Historique | Éditions précédentes, privées, paginées, 90 jours par défaut. |
| Favoris | Favoris privés, paginés, sans expiration. |

La carte météo privilégie une lecture en quelques secondes : température actuelle
à Antibes, ciel, ressenti, minima/maxima, pluie et vent, puis quatre créneaux
horaires et trois jours en lignes compactes. Les chiffres proviennent directement
du [snapshot Open-Meteo](https://open-meteo.com/en/docs), avec son heure de collecte
Paris dans le pied de carte. Il s'agit du dernier relevé collecté, actualisé par
le briefing de 07:30 ou le bouton Actualiser, sans actualisation en continu.
Les données manquantes ne sont pas estimées par le modèle et une ancienne archive
sans température actuelle conserve l'intitulé « prévisions ». Les détails et
interactions restent accessibles dans le menu, sans conseil long sur la carte.

On peut aussi mentionner le bot pour discuter normalement. Les instructions et
préférences du salon sont injectées dans sa session, et les fils créés par
Discuter conservent le contexte de la publication d'origine. Après un changement
d'instructions, utiliser `/new` dans la conversation concernée si sa session
existante doit adopter immédiatement le nouveau contexte. Les outils de chat
exposent les briefings, la mémoire et les outils de production ; ces derniers
exigent le grant du clic propriétaire et le fil associé. Aucun shell/kubectl
n'est donné au modèle.

La vérification de mise en service a identifié `kube-flannel` seul comme CNI,
sans conteneur de contrôle des NetworkPolicies dans son DaemonSet. La policy
Hermes reste déclarée dans Git, mais son application réseau n'est pas garantie
sur ce cluster : [Flannel nécessite un contrôleur de policy complémentaire](https://github.com/flannel-io/flannel/blob/master/Documentation/netpol.md).
Le RBAC a été vérifié séparément : lecture des Pods et Applications autorisée,
lecture des Secrets et création de Deployments refusées au compte Hermes.
Une évolution du réseau du cluster doit suivre son propre cycle de changement.

Commandes sans mention, dans un salon géré : `!briefing refresh`, `!briefing
status`, `!briefing history`, `!briefing saved`. Les deux dernières livrent un
index en DM ; les boutons donnent accès aux fiches complètes. Le salon CKA et son cron sont retirés ; ses données restent dans les sauvegardes.
Les favoris déjà enregistrés restent consultables depuis les salons actifs.

## Messages, archives et préférences

La base `/opt/data/daily-briefing/state.sqlite3` contient les sources normalisées,
les éditions, l'outbox, les messages permanents, les interactions idempotentes,
les favoris, les scores de préférence et les tentatives CKA. Les URLs sans
tracking et les identifiants de sources empêchent les doublons ; le modèle ne
peut pas publier une URL inventée à la place d'une source collectée. Les sources
ne peuvent apparaître qu’une fois dans une édition : LabOps synthétise son unique
snapshot en un item. Les erreurs de validation connues donnent une consigne de
correction au modèle ; le texte libre des erreurs externes n’est jamais exposé.
Les sources
déjà publiées sont exclues des nouvelles éditions, sauf météo, état et exercices
explicitement configurés pour pouvoir être revisités.

Les publications sont archivées avant l'envoi, puis le worker édite le même
message. Après une coupure Discord, seule la dernière édition en attente est
affichée ; les autres restent consultables. Un envoi interrompu est récupéré en
recherchant le marqueur du bot avant de créer un message. Le nettoyage ne touche
qu'aux doublons portant ce marqueur et publiés par ce bot, dans les salons gérés.
Il ne supprime pas les messages humains ni les fils de discussion. Les fils sont
auto-archivés par Discord après inactivité. Les favoris et éditions référencées
par eux échappent à la purge des 90 jours.

## Secrets, sauvegarde et reconstruction

Bitwarden est propriétaire du token Discord, du mot de passe de chiffrement et
des credentials R2. Git ne conserve que les mappings. L'authentification Codex
est un état généré dans `auth.json`, protégé sur le PVC et dans les archives
chiffrées. Ne pas copier la session de la machine Codex ni saisir une clé OpenAI.
Le propriétaire effectue l'approbation OAuth et peut révoquer/recréer le grant
sans éditer manuellement les chaînes de refresh tokens.

La sauvegarde `hermes-backup`, suspendue avant activation, est prévue à 03:10
Europe/Paris. Elle utilise l'API SQLite online backup, vérifie l'intégrité de
chaque base, copie les fichiers ordinaires avec détection des modifications,
puis chiffre l'archive avec `rclone crypt`. Les symlinks, sockets, locks et caches
reconstructibles sont exclus. L'extension montée depuis Git est reconstruite par
Kustomize. L'archive est envoyée au préfixe dédié
`bingops-cnpg-labprod/hermes-files`, relue et comparée par SHA-256 avant la purge
à 30 jours. Les credentials réutilisés sont limités au bucket existant, pas au
préfixe : c'est la frontière d'accès réelle, commune aux sauvegardes LabOps.
Pour une isolation supplémentaire, provisionner un bucket/key dédié dans la
stack Cloudflare avant de modifier ce remote.

Le conteneur de snapshot monte le PVC en écriture pour permettre à SQLite de
créer ses fichiers de coordination `-wal`/`-shm` lorsqu'une base WAL inactive
n'en possède plus. Les connexions aux bases sources restent en `mode=ro` et
la copie utilise l'API online backup ; ne pas utiliser `immutable=1` sur ces
bases vivantes. Cette contrainte est décrite dans la
[documentation SQLite](https://sqlite.org/wal.html#read_only_databases).
Le conteneur d'envoi ne monte pas le PVC, seulement l'archive de staging.

Les snapshots sont cohérents par base SQLite et fichier ; ils ne constituent
pas une transaction globale entre toutes les bases Hermes. La rotation OAuth
peut invalider un ancien refresh token restauré : la récupération peut nécessiter
une nouvelle approbation. Les outils de restauration et les conditions de reprise
sont décrits dans [SETUP.md](SETUP.md#restauration). Le mot de passe crypt est
indispensable pour récupérer les archives et doit rester récupérable dans le
coffre de l'opérateur. Aucun test local ne prouve la disponibilité du vrai bucket
ou l'utilisabilité d'une vraie sauvegarde de production.

Réponses au contrat de reconstruction :

- Un nouvel opérateur suit SETUP.md et ce runbook, sans historique de chat.
- Les seuls inputs non Git et leur récupération/rotation sont listés dans SETUP.md.
- Réconciliation, configuration locale et récupération des messages sont idempotentes ; une reprise depuis un snapshot peut nécessiter une nouvelle connexion OAuth.
- Argo possède les ressources, Bitwarden les inputs, Hermes le runtime et ses crons. Ordre : stockage/réseau → mappings → compte → un replica → validation des réponses et sauvegardes.
- Les vérifications ordinaires lisent les statuts, jamais les Secrets, auth.json ou les logs de login.

## Validation et maintenance

Depuis la racine LabOps, avec PyYAML, croniter et discord.py installés dans un
environnement de test isolé :

```sh
python3 -m unittest discover -s apps/workloads/hermes/tests -v
python3 apps/workloads/hermes/build_inventory.py --check
kubectl kustomize --enable-helm apps/workloads/hermes/clusters/labprod > /tmp/hermes.yaml
python3 apps/workloads/hermes/tests/check_render.py < /tmp/hermes.yaml
kubectl kustomize apps/gitops/clusters/labprod >/dev/null
shellcheck apps/workloads/hermes/backup/upload.sh
```

Le workflow dédié ajoute le chargement du plugin et la réconciliation des crons
dans l'image Hermes épinglée, réseau désactivé. Localement, ce contrôle peut être
fait contre la source officielle via `HERMES_SOURCE_DIR=... python3
apps/workloads/hermes/tests/native_contract.py`. Le test de chiffrement local
utilise rclone s'il est disponible. La readiness vérifie le heartbeat du worker,
pas une fausse réponse de modèle. Toute mise à jour des ConfigMaps modifie leur
empreinte, donc le Pod adopte le code et la configuration en passant par Argo.
La ConfigMap du code utilise explicitement `ServerSideApply=true` : son contenu
dépasse 256 Kio et ne doit pas être dupliqué dans l’annotation client
`last-applied-configuration`, limitée par Kubernetes à 262144 octets.

Références : [plugins Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins),
[cron natif](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron),
[Discord Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/discord),
[image Docker](https://hermes-agent.nousresearch.com/docs/user-guide/docker),
[Open-Meteo](https://open-meteo.com/en/docs).

## Agent de mise à jour

Le bouton **Mettre à jour** du briefing software-updates prépare une sélection
multiple de versions puis lance un agent propriétaire. Le workflow et Argo
valident séparément préparation et déploiement. La connexion GitHub dédiée reste
un prérequis explicite : [configuration et limites](UPDATES.md). La veille est
quotidienne à 07:46 Paris et les versions encore en attente restent présentes.

## Connexion Spotify

Une autorisation OAuth PKCE initiale par lien temporaire enregistre le refresh
token directement sur le PVC sauvegardé, sans script local ni copie manuelle.
Le callback HTTPS exact est `https://lab.bingo/integrations/spotify/callback`,
accessible par le tunnel existant et l'Ingress LAN. Aucun Client Secret ni
reconnexion quotidienne n'est requis. Le parcours local avec Bitwarden reste
disponible comme alternative. La procédure, l'expiration à six mois et la
récupération sont décrites dans [SPOTIFY.md](SPOTIFY.md). Le [briefing musical](MUSIC.md)
utilise le catalogue Spotify de façon déterministe, sans donner ces données au modèle.

## Vide-tête et idées de produits

Le [vide-tête personnel](INBOX.md) capture les messages texte sans mention dans
`「🧠」vide-tete`, les classe avec un agent natif borné et conserve tâches, idées
et rappels. Un tableau propose trois priorités et les boutons Fait, Reporter et
Rappeler. La notification des rappels utilise un cron natif sans modèle.

Le briefing [idées d'apps personnelles](IDEAS.md) propose cinq pistes à 07:56 Paris :
usage quotidien, bénéfice, première version et effort estimé, avec sources et historique.

## Fonctions qui appellent Codex

| Fonction | Appel au modèle |
| --- | --- |
| Conversations avec Hermes et questions sur un briefing | Oui |
| Briefings trends, status, software-updates, emplois, apps personnelles et découverte | Oui pour la sélection/synthèse ; collecte directe |
| Météo | Oui pour la synthèse courte ; chiffres Open-Meteo affichés directement |
| Vide-tête | Oui pour comprendre/classer les messages ; rappels et boutons sans modèle |
| Correction d’incident / agent de mise à jour | Oui après un clic explicite et les contrôles d’autorisation |
| Détection, transmission, cartes d’alerte, fils et rappels | Non |
| Sélection musicale Spotify, favoris, préférences et historique | Non |
| Réconciliation Discord, métriques et sauvegardes | Non |

Ces appels utilisent le fournisseur natif `openai-codex` et l’OAuth du compte.
L’arrivée d’une alerte n’appelle aucun agent ; seul le clic de correction peut
lancer un diagnostic. Les grants et limites opérationnelles restent inchangés.
