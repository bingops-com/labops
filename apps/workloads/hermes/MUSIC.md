> Désactivé le 30 décembre 2026 à la demande du propriétaire. Les salons et
> tâches associés sont retirés ; voir README.md pour la configuration active.

# Cinq découvertes musicales quotidiennes

`music_briefing` dans `clusters/labprod/briefings.yaml` possède le nom du salon,
l'activation et l'horaire : **07:57 Europe/Paris**. Le bot existant crée le salon
privé `「🎧」music-discovery` dans `〔📰〕 daily briefing`, avec les mêmes droits
propriétaire/bot que les autres briefings personnels. Aucun second bot, token,
webhook ou scope OAuth n'est nécessaire.

## Sélection

Le connecteur lit le propriétaire (`/me`), pagine toutes ses playlists et ne
prend comme références que celles **dont ce compte est propriétaire**. Les
playlists suivies appartenant à d'autres comptes ne sont pas des playlists
personnelles. Aucune playlist Spotify n'est créée ou modifiée.

Les artistes figurant dans ces playlists servent de points de départ pour
consulter leurs albums et singles. Chaque édition propose cinq titres absents
des playlists personnelles lues, en privilégiant cinq artistes différents et
leurs sorties les plus récentes. Ce sont des découvertes dans le catalogue
d'artistes déjà présents, pas une promesse de découvrir de nouveaux artistes
ni une garantie que l'utilisateur n'a jamais entendu ces titres ailleurs.

Le 3 décembre 2026, `/recommendations` a répondu 404 pour l'application configurée,
alors que la lecture des catalogues artistes/albums fonctionne. Le connecteur
ne dépend pas de cet endpoint ni de champs de popularité/genres supprimés.
Il n'invente pas de catégories de goûts et ne demande pas à Codex d'analyser
les playlists. Titres, artistes et dates proviennent du catalogue Spotify ;
chaque lien direct utilise un identifiant de titre validé.

## Exclusion stricte des morceaux connus

Avant **chaque sélection**, y compris « Autres titres », le connecteur relit
toutes les pages des playlists personnelles. Aucun cache ni échantillon ne sert
à valider l'absence. Une limite défensive de 200 pages de titres et 100 pages de
playlists borne les appels : si elle est atteinte ou qu'une playlist personnelle
ne peut pas être lue, aucune édition n'est publiée. Augmenter
`max_playlist_pages` dans Git si la collection dépasse cette limite.

Le filtrage croise les IDs Spotify, IDs de relinking, l'ISRC quand il est fourni
et le titre/artiste normalisé. Les variantes entre parenthèses, les suffixes
d'édition après un tiret et les accents sont normalisés pour écarter prudemment
les rééditions connues. Cela peut écarter des versions distinctes d'un morceau
possédé. Spotify ne permet pas de reconnaître universellement toutes les
réinterprétations avec métadonnées différentes.

Les snapshots de toutes les playlists personnelles sont revérifiés avant mise
en file. Une modification concurrente annule la sélection et exige une nouvelle
exécution. La vérification décrit l'état des playlists à cet instant ; une
modification après publication n'efface pas rétroactivement l'historique.
Un retry du cron ne recrée pas une édition déjà préparée le même jour. Les
titres proposés durant les 90 jours d'archive, favoris et exclusions explicites
sont également écartés.

Si cinq titres vérifiés ne sont pas trouvés dans le budget de 16 artistes et de
trois sorties par artiste, la dernière édition datée est conservée. Le bot ne
complète pas avec des titres connus. Les erreurs 502/503/504 sont retentées une
fois ; un 429 ou une autre erreur interrompt la préparation. Relancer plus tard,
sans contourner les limites Spotify. `max_api_calls: 400` borne aussi le nombre
total d'appels par sélection, retries inclus.

## Affichage et interactions

Un message permanent présente cinq titres numérotés, chacun avec son artiste,
un lien **Écouter sur Spotify** et sa date de sortie lorsqu'elle est disponible.
Les dates sont en français et respectent la précision fournie par Spotify
(année, mois ou jour). Le pied de carte indique la date de sélection, y compris
dans l'historique ; les dates de sortie ne sont pas celles de la sélection.
Le menu reprend les mêmes numéros pour retrouver un titre sans ambiguïté.
Le worker édite ce même message ; les éditions intermédiaires après une absence
ne sont pas publiées en rafale. Les anciennes éditions restent consultables
90 jours et les favoris sont conservés sans expiration.

- Le menu de titres ouvre une fiche privée avec le lien Spotify et la date.
- **Enregistrer** conserve le titre dans le bot, sans écrire chez Spotify.
- **Plus/Moins de cet artiste** conserve un choix explicite. Répéter le même clic
  ne cumule pas les votes. Les choix positifs augmentent la priorité ; un score
  d'artiste négatif l'écarte.
- **Autres titres** refait une sélection complète, avec un cooldown de cinq minutes.
- **Historique** ouvre les sept dernières éditions ; **Favoris** affiche les
  quinze derniers favoris. L'archive conserve toutes les éditions de 90 jours.

Tous les callbacks vérifient le propriétaire et le serveur. Les administrateurs
conservent leurs privilèges Discord habituels. Les contrôles musicaux n'injectent
pas ces données dans un outil modèle ou un fil « Ask Hermes ».

## Planification, persistance et reconstruction

Le cron natif `labops-music:daily` utilise **`no_agent: true`** : le script
déterministe constitue toute la tâche. Aucune génération IA ne prépare cette
sélection. Son stdout ne contient que statut, nombre et identifiant d'édition.
La livraison native est `local` ; le worker du bot existant publie l'outbox.

Hermes exige que les scripts cron résident sous `HERMES_HOME/scripts`. Le code
Git est donc monté en lecture seule aussi dans `/opt/data/scripts/labops-music`,
depuis le même ConfigMap à empreinte que le plugin. Ne pas copier une version
modifiable sur le PVC ni désactiver le garde de chemins du planificateur.
La réconciliation idempotente conserve la prochaine occurrence. Désactiver
`music_briefing.enabled` met le cron en pause, sans supprimer salon ou données.

`/opt/data/integrations/spotify/music.sqlite3`, mode `0600`, contient éditions,
préférences explicites, favoris et IDs du message/salon. Il est séparé du Store
générique des briefings et n'est pas exposé dans ses outils, sources ou prompts.
Le worker reprend un envoi interrompu par l'identifiant persistant du menu sur
les messages du bot ; il reconnaît aussi l'ancien marqueur de pied de carte.
Une mise à jour d'affichage repeint le même message avec l'édition existante,
sans relire Spotify ni changer les titres, favoris ou préférences.
L'état musical est couvert par le snapshot SQLite et la sauvegarde chiffrée
existants. Un verrou POSIX privé partagé entre processus protège les rotations
OAuth du cron, du gateway et du callback. Les `.lock` reconstructibles sont
exclus des sauvegardes.

Ordre : restaurer stockage, mot de passe de sauvegarde et dernier snapshot →
vérifier le grant [Spotify](SPOTIFY.md) → réconcilier ConfigMaps et montage de
script → un replica du bot → vérifier cron et outbox. Git possède code/horaires,
le propriétaire possède le consentement, Hermes l'état généré du PVC. Aucun
nouvel input secret indépendant.

Pour une première édition ou une reprise idempotente aujourd'hui :

```sh
kubectl --context labprod -n hermes exec deployment/hermes-agent -c hermes-agent -- /opt/hermes/.venv/bin/python -B /opt/data/scripts/labops-music/spotify_music.py
```

Vérifier uniquement `music_health` dans le Store principal et `collection` dans
le Store musical : compteurs de playlists/titres, scan complet et cinq éléments
livrés. Ne pas afficher le grant, les en-têtes HTTP ni les données privées de
playlists dans des logs ou du contexte modèle. Le contrat natif exécute le vrai
runner `no_agent` sur une fixture désactivée sans réseau ; les tests de sélection
utilisent uniquement des données fictives.
