# Spotify : connexion persistante

Le propriétaire autorise Spotify une fois sur son ordinateur. Le bot renouvelle
ensuite son accès sans connexion interactive à chaque briefing ou redémarrage.
Le Client Secret n'est pas nécessaire : l'intégration utilise OAuth PKCE S256.
Le flux Client Credentials seul ne permet pas de lire les playlists privées.

Cette livraison prépare uniquement l'authentification en lecture seule. Elle
n'ajoute ni salon musique ni tâche de recommandation et ne transmet aucune donnée
Spotify à Codex. Les préférences musicales pour un futur briefing doivent être
fournies directement par le propriétaire ; la
[politique Spotify, III.13–14](https://developer.spotify.com/policy)
interdit l'analyse de contenu pour construire un profil et son ingestion dans
un modèle IA. Aucun contenu, nom de playlist ou titre n'est collecté par le
worker d'authentification.

## Prérequis externes

Le propriétaire possède l'application dans le
[Developer Dashboard](https://developer.spotify.com/dashboard) :

- Client ID public : `eeb022b993b94aef94a3fcc529d89eac`.
- Redirect URI exacte : `http://127.0.0.1:8765/callback`.
- Scope minimal : `playlist-read-private`, sans écriture ni modification des
  playlists. Il n'est pas nécessaire de rendre les playlists publiques.
- En mode développement, vérifier l'abonnement Premium du propriétaire de
  l'application et l'autorisation du compte utilisateur dans le dashboard
  ([règles officielles](https://developer.spotify.com/documentation/web-api/concepts/quota-modes)).

Ces réglages et l'approbation OAuth appartiennent au propriétaire Spotify ; ils
ne peuvent pas être reconstruits par Kubernetes. Git possède le Client ID, la
redirect URI et les mappings, jamais le Client Secret ni un jeton.

## Première autorisation

Depuis un checkout du dépôt, sur **l'ordinateur qui ouvre le navigateur**,
avec Python 3.10+ standard :

```sh
python3 apps/workloads/hermes/spotify_connect.py
```

Pour préparer une copie autonome à télécharger sur cet ordinateur depuis un
environnement distant, sans démarrer OAuth :

```sh
python3 apps/workloads/hermes/spotify_connect.py --bundle /tmp/hubertnetes-spotify-connect.py
```

Télécharger cette copie puis exécuter localement :

```sh
python3 hubertnetes-spotify-connect.py
```

Le programme écoute uniquement sur `127.0.0.1:8765` pendant dix minutes, ouvre
Spotify et vérifie le paramètre `state` et le challenge PKCE. Le port doit être
libre. Un serveur lancé dans un terminal distant n'est pas accessible par le
`127.0.0.1` du navigateur local. Aucun Ingress public, tunnel ou webhook Discord
n'est nécessaire. `--no-browser` affiche le lien à ouvrir sur le même ordinateur.

Après approbation, le fichier privé
`~/.config/hubertnetes/spotify-credentials.json` contient le refresh token,
le Client ID, le scope et la date d'autorisation. Son mode est `0600` sur les
systèmes POSIX ; sur Windows, conserver le fichier dans le profil personnel avec
des ACL limitées au propriétaire. Aucun access token n'est sauvegardé. Le
programme n'affiche jamais le code OAuth ou les jetons. Il refuse d'écraser un
fichier existant sans `--replace`. `--output` permet de choisir explicitement un
autre fichier.

Créer dans **Bitwarden Secrets Manager**, projet `labprod`, un secret
`hubertnetes_spotify_credentials` dont la valeur est **le JSON complet du fichier**.
Ne pas le coller dans le chat, une issue ou Git. La machine Bitwarden utilisée
par les mappings Hermes doit pouvoir lire ce secret. Transmettre uniquement
l'UUID de ce secret à l'opérateur, puis préparer le mapping :

```sh
python3 apps/workloads/hermes/configure_spotify.py --credentials-id UUID_DU_SECRET
```

Le helper idempotent ne lit aucun secret. Il déclare un `BitwardenSecret`
`hermes-spotify`, l'ajoute à Kustomize et annote le Pod pour le redémarrer. Faire
relire, committer et réconcilier ce changement par le cycle GitOps habituel.
L'opérateur vérifie la connexion avant que le propriétaire retire sa copie
locale, si elle n'est plus nécessaire. Le coffre doit rester la source de
récupération indépendante du cluster.

## Runtime et vérification sans divulgation

Le Secret Kubernetes optionnel `hermes-spotify` fournit
`HERMES_SPOTIFY_CREDENTIALS` au Pod. Tant que le mapping n'est pas créé, le bot
continue à fonctionner avec `configured: false`.

Un listener du **bot Discord existant** lance un worker unique. Toutes les cinq
minutes, il vérifie l'accès et renouvelle le jeton avant expiration si nécessaire.
Les access tokens restent en mémoire. Toute rotation de refresh token est
enregistrée atomiquement, mode `0600`, dans
`/opt/data/integrations/spotify/credentials.json`, sur le PVC Hermes existant.
Le cache contient une empreinte de la graine Bitwarden : une nouvelle autorisation
remplace son état au prochain démarrage avec la nouvelle valeur du Secret.

Le worker ne collecte pas de playlists. La méthode opérateur
`Client.verify_read_access()` permet une vérification bornée de
`GET /v1/me/playlists?limit=1` et ne retourne que deux booléens ; les métadonnées
reçues ne sont ni persistées ni exposées au modèle. Ce contrôle n'est pas lancé
automatiquement et n'est pas un outil agent.

Le statut local `spotify_auth_health`, dans la table `meta` de
`/opt/data/daily-briefing/state.sqlite3`, contient uniquement `configured`,
`connected`, `authorization_required`, un éventuel code d'erreur autorisé et le
dernier heartbeat. Utiliser l'API `Store.get('spotify_auth_health')` dans le
conteneur pour le consulter ; ne jamais afficher l'environnement, le Secret ou
le fichier de credentials. `connected: true` prouve un renouvellement OAuth,
pas la lecture effective d'une playlist. Ce statut ne conditionne pas la
readiness du bot et ne désactive pas les alertes de production.

## Expiration, rotation et déconnexion

Selon la [documentation Spotify](https://developer.spotify.com/documentation/web-api/tutorials/refreshing-tokens),
les refresh tokens des applications du dashboard expirent **six mois après
l'autorisation** ; un renouvellement d'access token ne repousse pas cette date.
Une révocation peut imposer une reconnexion plus tôt. Il n'y a pas de connexion
manuelle quotidienne.

Sur `invalid_grant`, le cache efface le jeton devenu invalide et conserve un
marqueur d'arrêt. Le worker ne retente pas la même graine. Le statut indique
`authorization_required: true`. Relancer le helper local avec `--replace` après
avoir confirmé le fichier visé, remplacer le JSON dans Bitwarden puis redémarrer
le Deployment par le cycle GitOps. Sans changement de valeur, le marqueur reste
actif. Pour provoquer un rollout déclaratif après rotation dans le même item,
modifier `labops.bingops.com/spotify-credential-revision` dans `values.yaml` avec
une révision publique, par exemple la date de rotation. Un nouvel UUID via le
helper modifie aussi cette annotation.

Les pannes réseau et réponses temporaires sont retentées de façon bornée ;
`Retry-After` est respecté jusqu'à une heure. Les logs n'incluent que les codes
d'erreur autorisés et jamais la réponse Spotify ou une valeur privée.

Pour déconnecter le compte, révoquer l'application depuis
[Spotify → Applications](https://www.spotify.com/account/apps/), désactiver
`spotify.enabled` dans `briefings.yaml` et retirer le mapping par GitOps.
Le propriétaire doit confirmer séparément l'effacement du Secret précis et du
cache local privé. Retirer également la valeur du coffre et les copies locales.
Les sauvegardes chiffrées existantes expirent selon la rétention de trente jours ;
la révocation rend le grant inutilisable immédiatement.

## Récupération et responsabilités

Argo possède le Deployment, le code et le mapping ; Bitwarden possède la graine
initiale, Hermes le cache de rotation sur PVC, et le propriétaire Spotify le
consentement. L'ordre est : stockage et opérateur Bitwarden → restauration du
snapshot Hermes → mapping UUID → un seul replica → vérification du statut.

Le cache est inclus dans la sauvegarde chiffrée `hermes-files/` existante. Restaurer
**ensemble** le coffre et le cache le plus récent avant de réactiver une instance
peuplée. Ne jamais lancer deux instances avec le même cache. Une rotation peut
rendre la graine initiale ou une ancienne sauvegarde inutilisable ; dans ce cas,
une nouvelle autorisation du propriétaire est la récupération supportée. Git
seul ne restaure pas un grant OAuth. Le helper, les mappings et la publication du
cache sont réexécutables après échec partiel sans écrasement implicite du fichier
de consentement local.

Les tests hors ligne utilisent exclusivement des credentials fictifs et
vérifient PKCE, rejet d'un mauvais `state`, permissions, rotation persistante,
arrêt après révocation et mapping UUID idempotent. Ils ne prouvent pas qu'un
compte réel a été connecté.
