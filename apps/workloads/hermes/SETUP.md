# Configuration et validation — Daily Briefing

Cette procédure sépare les préparatifs du démarrage. Les inputs Discord et
Bitwarden sont renseignés ; la mise en service déclare maintenant un réplica et
la sauvegarde quotidienne. Sur une reconstruction, récupérer les inputs avant
de livrer ces ressources. L'approbation OAuth et les essais réels suivent le rollout.
Ne transmets jamais un token, mot de passe, auth.json ou kubeconfig dans le chat.

Depuis le 30 décembre 2026, daily briefing conserve seulement trends et
tech-discovery. Les anciens crons météo, emploi, idées, musique et vide-tête
sont désactivés et leurs salons sont retirés par IDs exacts. Spotify n'est plus
un input du bot actif ; ne pas recréer son callback. La configuration active et
les tombstones sont décrits dans [README.md](README.md).

## 1. Créer et inviter l'unique bot Discord

Dans le [portail développeur Discord](https://discord.com/developers/applications),
créer une application `Hubertnetes`, puis son bot. La garder privée et activer
**Message Content Intent**. Avec des IDs utilisateurs numériques, Server Members
Intent n'est pas nécessaire. Aucun bot supplémentaire ni webhook par salon
n'est requis.

L'Application ID retenu est déclaré dans `briefings.yaml`. Après avoir installé
les mappings, l'opérateur peut activer Message Content Intent de façon idempotente
avec `python3 apps/workloads/hermes/discord_setup.py --apply`. Sans `--apply`,
ce helper vérifie seulement l'état. Il utilise le SDK Bitwarden déjà installé,
lit le token nommé via le bootstrap de `labprod`, garde les credentials en mémoire
et ne modifie que le flag limité autorisé par
[l'API Discord](https://docs.discord.com/developers/resources/application#edit-current-application).
Le statut public/privé de l'application reste un réglage du portail propriétaire ;
les accès aux salons et aux interactions sont filtrés séparément par le bot.

Dans OAuth2 / URL Generator : choisir les scopes `bot` et `applications.commands`.
Autoriser uniquement View Channels, Send Messages, Embed Links, Read Message
History, Manage Channels, Manage Roles, Create Public Threads et Send Messages in Threads.
Manage Roles est nécessaire pour gérer les permissions des salons privés.
Ne pas donner Administrator ni Manage Server. Le masque correspondant est
`309506165776` ; l'invitation peut être construite avec l'Application ID public :

```text
https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot%20applications.commands&permissions=309506165776
```

Inviter le bot sur le serveur choisi. L'extension créera les catégories privées et
ses salons ; ne pas créer huit bots ni huit connexions OAuth. Si une catégorie
homonyme existe déjà, utiliser une catégorie réservée ou renseigner son
`category_id` explicitement dans `briefings.yaml`. Le bot refuse d'adopter une
catégorie ambiguë ou publique par simple nom. Un canal explicitement fourni doit
appartenir à une catégorie gérée. Réserver ces ressources à cette application.

Activer le mode développeur dans les paramètres avancés Discord, puis copier :

- l'ID du serveur ;
- ton ID utilisateur (le propriétaire autorisé) ;
- éventuellement l'Application ID pour retrouver l'application, sans secret.

## 2. Stocker les deux nouveaux secrets dans Bitwarden

Utiliser **Bitwarden Secrets Manager**, organisation et projet `labprod`
existants, et non une note en clair dans Git :

| Entrée Bitwarden | Valeur | Usage / récupération |
| --- | --- | --- |
| `hubertnetes_bot_token` | Token du bot Discord | Lu par le gateway ; réinitialisable dans le portail développeur. |
| `hubertnetes_bot_password` | Mot de passe aléatoire d'au moins 32 caractères généré par le coffre | Chiffrement rclone crypt ; indispensable pour récupérer les archives. Ce n'est pas un mot de passe de compte Discord. |

Les UUID fournis par l'opérateur sont enregistrés dans
[`secrets.yaml`](clusters/labprod/secrets.yaml), sans lire leurs valeurs.
Les IDs serveur/propriétaire sont renseignés dans `briefings.yaml` et la liste
d'autorisation du bot ; ne pas les confondre avec l'Application ID d'invitation.

Le machine account existant doit pouvoir lire ces deux entrées du projet.
Conserver une récupération du mot de passe de sauvegarde dans le coffre de
l'opérateur. Perdre cette valeur rend les anciennes archives irrécupérables.
Les credentials R2 du bucket `bingops-cnpg-labprod` et le bootstrap Bitwarden
existent déjà ; l'intégration réutilise leurs mappings, sans créer de bucket ou
credential Cloudflare supplémentaire.

Copier seulement les **UUID d'entrées** de Secrets Manager. Les noms d'entrées
facilitent la lecture humaine mais ne suffisent pas aux mappings Kubernetes.
Ne pas coller les valeurs dans une commande, un fichier versionné ou le chat.

Rotation : réinitialiser le token côté Discord, mettre à jour la même entrée
Bitwarden, puis faire un rollout déclaratif du Pod pour recharger son env. Pour
changer le mot de passe crypt, conserver l'ancien dans le coffre et utiliser un
nouveau préfixe d'archives ; ne pas rendre les anciens snapshots illisibles en
remplaçant simplement la seule copie de la clé. Pour une perte OAuth, révoquer
le grant et refaire le login natif, sans copier une session d'un autre outil.

## 3. Préparer les mappings et les IDs dans le dépôt

Depuis `/home/dev/projects/labops`, avec Python et PyYAML disponibles :

```sh
python3 apps/workloads/hermes/configure.py \
  --guild-id ID_DU_SERVEUR \
  --owner-id TON_ID_UTILISATEUR \
  --discord-token-id UUID_BITWARDEN_TOKEN_DISCORD \
  --backup-password-id UUID_BITWARDEN_MOT_DE_PASSE_BACKUP
```

Remplacer ces quatre placeholders par les IDs, **pas par les secrets**.
Le helper valide leur forme, met à jour les fichiers de configuration et ajoute
le bootstrap namespace-local Bitwarden ainsi que les mappings. Il ne contacte
aucun serveur, ne lit aucun secret et ne fait ni push ni apply. Il est
idempotent. Sans `--activate`, il conserve l'état d'activation déjà déclaré ;
il ne démarre ni n'arrête une instance existante. Pour préparer une maintenance
ou une restauration, déclarer zéro réplica et suspendre la sauvegarde dans Git.

Si tu préfères, communiquer uniquement ces quatre IDs à l'agent après avoir
créé le bot et les entrées ; il exécutera cette préparation locale. Les horaires
validés sont déjà configurés de **07:30 à 07:58, Europe/Paris**.

## 4. Compte ChatGPT/Codex : ce qui sera fait au démarrage

Il faut un compte donnant accès à Codex et une session navigateur avec ce compte.
**Aucune clé API OpenAI n'est nécessaire.** Le fournisseur est `openai-codex`,
et non `openai-api`. Les modèles et quotas dépendent du compte ; aucune
entitlement n'est présumée à partir d'un nom de modèle.

La configuration de mise en service utilise `gpt-6-sol`, défaut natif de Hermes,
et le helper avec `--model NOM_DU_MODELE --activate` déclare un réplica et les
sauvegardes. Vérifier le catalogue du compte après le login et ajuster ce pin si
nécessaire. La publication/PR/merge suit la procédure autorisée de LabOps.

Le premier Pod s'arrête dans l'init container `auth-device-login` en attendant
l'approbation. **Le propriétaire seul** consulte alors ce flux privé :

```sh
kubectl --context labprod -n hermes logs deployment/hermes-agent -c auth-device-login -f
```

Ouvrir la page officielle indiquée, vérifier le compte et autoriser la demande.
Ne pas copier le code ou la sortie des logs dans le chat. Le token rafraîchissable
est écrit par le mécanisme natif dans `/opt/data/auth.json`. Les redémarrages
réutilisent ce volume. En cas d'expiration du challenge, relancer le Pod par une
modification déclarative de rollout, puis approuver la nouvelle demande.
Ne pas activer `forceRelogin` pour les redémarrages ordinaires.

Sur demande explicite du propriétaire, un opérateur peut renvoyer le challenge
courant au seul ID Discord configuré :
`python3 apps/workloads/hermes/discord_setup.py --resend-login`.
Le helper vérifie l'identité de l'application, lit les logs en mémoire et poste
le code uniquement en MP Discord ; sa sortie contient seulement le statut et
les identifiants du message. Il refuse un challenge absent/expiré et n'envoie
rien si le login est déjà terminé. Ce renvoi ponctuel n'active pas les briefings
et ne change pas la configuration du Pod.

Après connexion et création des salons, mentionner Hermes pour un essai, puis
utiliser son sélecteur `/model` si nécessaire. Pour conserver le modèle choisi
après redémarrage, reporter le même ID dans `values.yaml` : Git possède la
configuration. Le rôle model/provider est distinct des permissions du bot.

## 5. Validation après activation

Contrôles sans lecture de secrets :

```sh
kubectl --context labprod -n argocd-system get application hermes-labprod
kubectl --context labprod -n hermes get deployment,pods,pvc,cronjob,jobs,networkpolicy
kubectl --context labprod auth can-i list pods --as=system:serviceaccount:hermes:hermes-agent
kubectl --context labprod auth can-i get secrets --as=system:serviceaccount:hermes:hermes-agent -n hermes
```

Résultats attendus : application Synced/Healthy après login, un replica prêt,
PVC Bound, dernier `can-i` à `no`, huit salons répartis dans les deux catégories
privées. Les observations restent en lecture ; la correction après clic utilise
une identité distincte aux droits bornés, décrite dans PRODUCTION.md. Vérifier séparément la
visibilité de l'application dans son portail. L'API est jointe par
le endpoint CAPI `192.168.10.160:6443`, autorisé explicitement en egress ; ajuster
la configuration et la policy ensemble si l'endpoint change.

Dans Discord, pour chaque salon :

1. `!briefing refresh`, puis constater une carte sourcée, son menu et quatre actions.
2. Sélectionner une information, retrouver les sept actions de sa fiche, lire ses détails, enregistrer et retrouver le favori.
3. Cliquer Plus/Moins et vérifier que Hermes retrouve la préférence en discussion.
4. Discuter, puis poser une question en le mentionnant dans le fil créé.
5. Vérifier qu'un autre utilisateur ne peut pas actionner les boutons.
6. Laisser passer une seconde édition et vérifier que le même message est édité,
   que l'historique reste consultable et que le favori n'a pas disparu.
7. Effectuer un remplacement de Pod autorisé et déclaratif, puis vérifier mémoire,
   favoris, boutons existants et réutilisation OAuth sans nouvelle approbation.

Le premier backup réel doit se terminer avec succès. Pour un essai immédiat,
créer un Job depuis le CronJob uniquement lors de cette validation autorisée ;
la configuration persistante reste le CronJob déclaré. Le test doit ensuite
inclure un téléchargement/déchiffrement et une restauration sur un **PVC jetable
vide**, pas sur la production. Le succès du Job et son message de vérification
ne révèlent aucune valeur sensible. Une nouvelle base vide n'est pas un test de
restauration d'une vraie sauvegarde.

## Restauration

Ne pas détruire ou remplacer le PVC `hermes-agent` pour tester cette procédure.
Toute suppression de namespace/PVC exige l'accord sur le nom exact et l'impact.

1. Faire livrer via Git une maintenance avec zéro replica et backup suspendu ;
   attendre l'arrêt du gateway. Suspendre aussi les crons natifs en arrêtant le
   writer. Ne jamais réactiver un ancien grant OAuth en parallèle du nouveau.
2. Restaurer les mappings Bitwarden. Avec le même mot de passe crypt et le même
   remote que `backup.yaml`, lister les noms déchiffrés `encrypted:snapshots`.
   Ce listing ne contient pas les valeurs des credentials. Choisir le timestamp
   UTC d'une archive connue et conserver l'ancien volume intact.
3. Le template `clusters/labprod/restore-job.yaml.example` télécharge et déchiffre
   l'archive, vérifie les chemins, les types de fichiers et l'intégrité SQLite,
   puis restaure uniquement vers un PVC vide. Pour un test, remplacer son
   `claimName` par le nom du PVC jetable explicitement autorisé.
4. Pour une restauration GitOps, copier le template vers `restore-job.yaml`,
   remplacer `CONFIGURE_SNAPSHOT_UTC`, ajouter temporairement cette ressource
   au Kustomization, puis livrer ce changement revu. Kustomize résout ainsi le
   nom avec empreinte du ConfigMap de scripts ; ne pas appliquer le template
   brut avec un nom de ConfigMap périmé. Garder le replica à zéro jusqu'au succès.
5. En cas de copie interrompue, le helper refuse d'écraser la cible partielle.
   Inspecter et faire approuver la cible exacte avant nettoyage ou remplacement.
   Un nouvel essai peut utiliser un autre PVC jetable vide.
6. Retirer le Job de restauration de Git après validation, rétablir les valeurs
   d'activation, puis vérifier bot, favoris, historique et sessions. Une ancienne
   authentification restaurée peut nécessiter un nouveau login OAuth.

Les snapshots contiennent des données privées, même chiffrés à distance : garder
archives déchiffrées et volumes de restauration privés, puis supprimer seulement
les artefacts jetables explicitement approuvés. Ne pas publier les dumps ou logs
contenant des données de session.

Le helper conserve les permissions et dates du répertoire racine du PVC : le
groupe `fsGroup` peut y écrire sans être propriétaire de cette racine. Il copie
les fichiers et sous-répertoires restaurés avec leurs métadonnées, sans tenter un
`chmod`/`utime` interdit sur le point de montage.

## État des preuves

Mise en service du 2 décembre 2026 : [PR #251](https://github.com/bingops-com/labops/pull/251),
[PR #252](https://github.com/bingops-com/labops/pull/252) et
[PR #253](https://github.com/bingops-com/labops/pull/253) fusionnées et application
réconciliée par Argo CD ; PVC Bound, mappings Bitwarden, permissions Discord et
RBAC observateur vérifiés. OAuth a été approuvé par le propriétaire ; huit tâches
natives ont répondu avec `gpt-6-sol` via `openai-codex`, puis les huit embeds ont
été publiés. Le remplacement de Pod a réutilisé l'authentification sans nouvelle
approbation. Les prochaines occurrences restent le lendemain, 07:30–07:58 Paris.
Les tests hors ligne, le rendu et le contrôle dans l'image Hermes publiée passent.

La [PR #254](https://github.com/bingops-com/labops/pull/254) a séparé les deux salons
LabOps des six salons personnels et réaffiché les huit cartes sur les mêmes IDs
de messages. La nouvelle collecte infrastructure conserve Argo et les événements ;
la sélection Singapour exige une mention explicite de sponsoring et ne prétend
plus que les candidatures MyCareersFuture sont accessibles sans Singpass.
La [PR #255](https://github.com/bingops-com/labops/pull/255) puis la
[PR #256](https://github.com/bingops-com/labops/pull/256) ont ajouté le récepteur
authentifié et basculé Alertmanager ; voir [les preuves production](PRODUCTION.md).
Le parcours de correction directe demandé remplace ensuite les propositions PR :
aucun accès GitHub en écriture n'est nécessaire aux opérations disponibles.

Le Job `hermes-backup-acceptance2-20261202` a envoyé une vraie archive sur R2 et
vérifié sa relecture chiffrée par SHA-256. L'archive `2026-12-02T15-37-14Z` a été
téléchargée/déchiffrée et restaurée sur le PVC distinct
`hermes-restore-acceptance2-20261202` : toutes les bases sont intègres, huit éditions
et huit références de salons, configuration, crons et présence du fichier OAuth
vérifiés, sans démarrer un deuxième gateway ni utiliser le grant cloné.

Les essais de validation sont des actions transitoires, pas de nouveaux services
Argo. Deux PVC de test sont conservés dans `hermes` :
`hermes-restore-acceptance-20261202` (premier essai, arrêté sur les métadonnées de
racine du montage) et `hermes-restore-acceptance2-20261202` (essai réussi). Ils
contiennent des données privées ; aucune suppression n'est faite sans accord
explicite sur ces noms. Ne jamais les monter dans le Deployment Hermes.
Le ConfigMap `hermes-restore-validation-scripts-20261202` et les Jobs
`hermes-snapshot-diagnostic-20261202`, `hermes-backup-acceptance-20261202`,
`hermes-backup-acceptance2-20261202`, `hermes-restore-acceptance-20261202` et
`hermes-restore-acceptance2-20261202` étaient uniquement les artefacts de ces essais
et ont été supprimés après vérification ; les deux PVC de restauration restent
conservés. Le CronJob de sauvegarde et le PVC de production restent en place.
Le diagnostic n'a pas téléchargé de données privées ni de grant en local.

**Acceptation humaine restante :** cliquer Enregistrer/Plus/Moins, retrouver le
favori et ouvrir Discuter avec une vraie question après le rollout. Les tests
d'interaction hors ligne ne remplacent pas ces clics propriétaire.
Le réseau actuel utilise Flannel sans contrôleur
de policy identifié ; ne pas assimiler la présence d'une NetworkPolicy à une
preuve d'isolation. Le contrôle CI global reste en échec sur le workflow Lobby
préexistant, inchangé dans cette livraison. Les helpers de préparation et tests
hors ligne ne font pas de déploiement ou d'envoi Discord.
