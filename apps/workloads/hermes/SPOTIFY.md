> Désactivé le 30 décembre 2026 à la demande du propriétaire. Les salons et
> tâches associés sont retirés ; voir README.md pour la configuration active.

# Spotify : connexion persistante

Le propriétaire autorise Spotify une fois depuis un lien temporaire préparé par
l’opérateur. Le bot enregistre le refresh token et renouvelle son accès sans
connexion quotidienne ni copie manuelle de jeton. Le Client Secret n’est pas
nécessaire : l’intégration utilise OAuth PKCE S256. Un flux Client Credentials
seul ne permet pas de lire les playlists privées.

L'authentification sert aussi au [briefing musical déterministe](MUSIC.md),
qui consulte les sorties des artistes des playlists personnelles et vérifie
que les titres proposés n'y figurent pas. Ce chemin n'injecte aucune donnée
Spotify dans Codex, ses outils ou ses prompts et ne construit aucun profil de
genres par IA. Les préférences sont les choix Plus/Moins fournis explicitement
dans Discord. La [politique Spotify, III.13–14](https://developer.spotify.com/policy)
reste la référence concernant l'analyse de contenu et son ingestion dans une IA.

## Prérequis externes

Le propriétaire possède l’application dans le
[Developer Dashboard](https://developer.spotify.com/dashboard) :

- Client ID public : `eeb022b993b94aef94a3fcc529d89eac`.
- Ajouter la Redirect URI exacte :
  `https://lab.bingo/integrations/spotify/callback`.
- Scope minimal : `playlist-read-private`, sans écriture ni modification des
  playlists. Il n’est pas nécessaire de rendre les playlists publiques.
- En mode développement, vérifier l’abonnement Premium du propriétaire de
  l’application et l’autorisation du compte utilisateur dans le dashboard
  ([règles officielles](https://developer.spotify.com/documentation/web-api/concepts/quota-modes)).

L’enregistrement de cette URL et le consentement appartiennent au propriétaire
Spotify et ne sont pas automatisables sans accès à son dashboard/navigateur.
Git possède le Client ID, les routes et le code ; aucun jeton ni Client Secret.

## Connexion hébergée, recommandée

Après déploiement GitOps, vérifier le heartbeat `spotify_callback_health` et la
réponse 400 sans paramètres sur l’URL HTTPS publique. Sur le LAN, vérifier aussi
l’Ingress et le certificat `hermes-spotify-tls` depuis le réseau concerné. Le
split DNS de `lab.bingo` aboutit à Traefik ; la route Internet passe par le tunnel
Cloudflare existant. Aucun DNS, tunnel ou compte externe supplémentaire n’est créé.
La règle Cloudflare exacte précède la route générale du Hub, qui reste inchangée.
Le nouveau Service ClusterIP 8790 ne route pas vers le port 8788 des alertes ni
vers une API/dashboard Hermes.

L’opérateur prépare le lien en exécutant **dans l’unique Pod existant** :

```sh
kubectl --context labprod -n hermes exec deployment/hermes-agent -c hermes-agent -- /opt/hermes/.venv/bin/python -B /opt/data/plugins/labops-daily-briefing/spotify_oauth.py
```

Cette commande écrit uniquement un challenge PKCE privé sur le PVC et affiche
un lien Spotify avec une validité de dix minutes. Transmettre ce lien uniquement
au propriétaire, qui l’ouvre, se connecte chez Spotify et approuve l’accès.
Aucun script local, mot de passe ou jeton ne doit être transmis à l’opérateur.
Ne pas partager le lien avec un autre utilisateur. Aucun endpoint public ne
permet de générer un lien de consentement.

Le callback vérifie l’hôte, le `state`, sa durée et son usage unique. Il consomme
la demande avant l’échange de code, vérifie le scope minimal et enregistre le
refresh token dans `/opt/data/integrations/spotify/credentials.json`, mode `0600`,
sans écraser une autorisation existante implicitement. Il ne montre aucun jeton
au navigateur, ne charge aucune ressource externe et désactive les logs d’accès
HTTP du serveur applicatif. La réponse est non cachable et ne transmet pas de
Referer. Le code traverse l’edge Cloudflare HTTPS déjà utilisé par LabOps ; PKCE
lie cet échange au vérificateur resté privé sur le PVC.

Une fois le consentement enregistré, le worker est réveillé pour vérifier le
renouvellement. Le statut `spotify_auth_health` permet de confirmer `connected:
true`. La page de retour confirme seulement l’enregistrement de l’autorisation.
Ne pas affirmer que le compte est connecté avant cette vérification.

Le fichier temporaire `pending-consent.json` est privé et supprimé lors du
callback. Un lien expiré peut être remplacé par la même commande. Une demande
encore valide refuse un second démarrage : attendre son expiration évite
d’invalider une approbation en cours. Un replay ne peut pas rééchanger le code.
Une erreur réseau après consommation exige un nouveau lien, sans reprise aveugle.

Pour remplacer un grant existant après autorisation explicite du propriétaire,
utiliser la même commande avec `--replace`. Ce drapeau autorise uniquement le
remplacement du fichier Spotify connu après un nouveau consentement réussi.
Ne pas effacer l’ancienne autorisation à l’avance. Les deux modes d’authentification
sont exclusifs : si `HERMES_SPOTIFY_CREDENTIALS` est fourni par Bitwarden, le
helper hébergé refuse de remplacer cette source. Suivre alors sa rotation dédiée.

## Alternative : consentement local et graine Bitwarden

Pour garder une copie indépendante dans Bitwarden, l’ancien parcours local reste
disponible. Ajouter aussi `http://127.0.0.1:8765/callback` au dashboard, puis,
sur l’ordinateur qui ouvre le navigateur, lancer avec Python 3.10+ standard :

```sh
python3 apps/workloads/hermes/spotify_connect.py
```

Pour préparer une copie autonome depuis un environnement distant :

```sh
python3 apps/workloads/hermes/spotify_connect.py --bundle /tmp/hubertnetes-spotify-connect.py
```

Télécharger cette copie et la lancer avec `python3 hubertnetes-spotify-connect.py`
sur l’ordinateur du navigateur. Le programme écoute uniquement sur
`127.0.0.1:8765` pendant dix minutes. Aucun port distant ne doit être confondu
avec le loopback local. `--no-browser` affiche le lien à ouvrir sur le même
ordinateur. Le fichier privé `~/.config/hubertnetes/spotify-credentials.json`
contient le refresh token, le Client ID, le scope et la date d’autorisation, sans
access token. Son mode POSIX est `0600` ; sur Windows, utiliser les ACL privées
du profil personnel. `--output` et `--replace` désignent explicitement un autre
fichier ou son remplacement. Le programme n’affiche jamais les codes ou jetons.

Créer dans **Bitwarden Secrets Manager**, projet `labprod`, un secret
`hubertnetes_spotify_credentials` dont la valeur est le JSON complet du fichier.
Le propriétaire conserve cette valeur dans le coffre et ne transmet que l’UUID :

```sh
python3 apps/workloads/hermes/configure_spotify.py --credentials-id UUID_DU_SECRET
```

Le helper idempotent ne lit aucun secret. Il déclare le `BitwardenSecret`
`hermes-spotify`, l’ajoute à Kustomize et annote le Pod. Relire, committer et
réconcilier ce changement par GitOps. La machine Bitwarden des mappings Hermes
doit pouvoir lire cet item. Après vérification du renouvellement dans le cluster,
le propriétaire peut retirer la copie locale qui n’est plus nécessaire.

## Runtime, expiration et vérification sûre

Un listener du bot Discord existant lance un worker unique. Toutes les cinq
minutes, il vérifie l’accès et le renouvelle avant expiration si nécessaire.
Les access tokens restent en mémoire ; les rotations de refresh token sont
publiées atomiquement sur le PVC. Le callback réveillant ce worker ne crée
aucune seconde connexion Discord ni tâche de briefing.

Sans variable Bitwarden, le client utilise exclusivement un grant marqué
`hosted_oauth`. Il ne reprend pas une ancienne graine Bitwarden implicitement
si le Secret est retiré. Avec `HERMES_SPOTIFY_CREDENTIALS`, la graine Bitwarden
prime et son empreinte détermine si le cache de rotation peut être réutilisé.
Une nouvelle valeur prend effet après le redémarrage déclaratif du Pod.

Le statut `spotify_auth_health`, dans la table `meta` de
`/opt/data/daily-briefing/state.sqlite3`, ne contient que `configured`, `connected`,
`authorization_required`, les codes d’erreur autorisés et un heartbeat.
`spotify_callback_health` indique séparément la disponibilité du serveur.
Lire ces clés avec `Store.get(...)`, sans afficher l’environnement, le Secret,
le cache ou les demandes en attente. Aucun des deux statuts ne conditionne la
readiness du bot ou les alertes de production.

`connected: true` prouve un renouvellement OAuth, pas la lecture d’une playlist.
La méthode opérateur `Client.verify_read_access()` permet une vérification bornée
de `GET /v1/me/playlists?limit=1` et ne retourne que deux booléens. Elle n’est pas
un outil agent ; ses métadonnées ne sont ni persistées ni exposées au modèle.

Selon la [documentation Spotify](https://developer.spotify.com/documentation/web-api/tutorials/refreshing-tokens),
les refresh tokens des applications du dashboard expirent **six mois après
l’autorisation** ; renouveler un access token ne repousse pas cette date. Une
révocation peut imposer une reconnexion plus tôt. Sur `invalid_grant`, le cache
efface le jeton invalide, conserve un marqueur d’arrêt et indique
`authorization_required: true`, sans retenter la même graine.

En mode hébergé, préparer un nouveau lien avec `--replace`. En mode Bitwarden,
refaire le consentement local, remplacer le JSON du coffre puis provoquer un
rollout déclaratif via l’annotation `labops.bingops.com/spotify-credential-revision`
de `values.yaml`, par exemple avec une date de rotation publique. Un nouvel UUID
via le helper modifie aussi cette annotation. Une graine inchangée ne réactive
pas un grant révoqué. Les pannes réseau sont retentées de façon bornée et un
`Retry-After` jusqu’à une heure est respecté ; aucun corps de réponse privé
n’est journalisé.

## Déconnexion, sauvegarde et reconstruction

Pour déconnecter le compte, révoquer l’application depuis
[Spotify → Applications](https://www.spotify.com/account/apps/), désactiver
`spotify.enabled`, `spotify.hosted_oauth` et `music_briefing.enabled`, puis retirer les routes et le Service
Spotify par GitOps. Le propriétaire confirme séparément l’effacement exact des
fichiers Spotify et, si utilisé, du Secret et de sa valeur Bitwarden. Retirer les
copies locales. Les archives chiffrées existantes expirent selon la rétention de
trente jours ; la révocation rend le grant inutilisable immédiatement.

Argo possède code, Deployment, Service, Ingress et routage du tunnel. Le
propriétaire Spotify possède l’application et le consentement ; cert-manager
possède le certificat LAN. Hermes possède le grant hébergé et son cache de
rotation sur le PVC. Le mode Bitwarden y ajoute une graine initiale indépendante.
Aucun droit Kubernetes de lecture/écriture des Secrets n’est ajouté au bot.

Le cache et ses rotations sont inclus dans la sauvegarde chiffrée `hermes-files/`
existante. Ordre : stockage, certificats et opérateur Bitwarden existant →
restauration du snapshot Hermes et éventuelle graine Bitwarden → un seul replica
Hermes → routes HTTPS/tunnel → vérification sûre des heartbeats. Ne pas lancer
deux instances avec le même cache. Une restauration d’une ancienne rotation,
l’expiration ou la révocation peut imposer une nouvelle autorisation. En mode
hébergé, il n’y a pas d’UUID Bitwarden à reconstituer : restaurer le snapshot
chiffré le plus récent, ou refaire le consentement si aucun grant valide n’est
récupérable. Git seul ne restaure jamais une autorisation OAuth. Le mot de passe
de chiffrement reste indispensable ; voir SETUP.md pour la restauration.

Les tests hors ligne utilisent uniquement des grants fictifs. Ils vérifient
PKCE, hôte/state, expiration, replay, remplacement explicite, rotation après
redémarrage, arrêt après révocation et ordre des routes. Ils ne prouvent pas
qu’un compte réel a été connecté. Le déploiement reste fonctionnel en attente
du premier consentement du propriétaire.
