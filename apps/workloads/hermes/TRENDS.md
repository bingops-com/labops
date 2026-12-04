# Trends — les événements à ne pas rater

Un seul salon privé `「🔥」trends` remplace ai-news et devops-news. Son briefing
quotidien est prévu à **07:34 Europe/Paris** : au maximum **un événement IA,
un DevOps et un Crypto**, présentés dans cet ordre sur une carte permanente.
Le salon cka-training et son cron sont retirés à la demande du propriétaire.

## Radar et sélection

La configuration centrale est `channels.trends` dans
`clusters/labprod/briefings.yaml`. Une seule carte garde au maximum un sujet
par domaine, dans l'ordre IA, DevOps, Crypto. Chaque choix porte un type :
**Actualité**, **Tendance émergente** ou **À explorer**, son fait daté, pourquoi
il compte, une action de lecture/essai éventuelle et un lien vérifiable. Une
piste à explorer exige une action explicite ; elle ne déclenche aucune opération.
Le modèle cherche le sujet le plus utile de chaque domaine, y compris une
évolution documentée à tester, et ne remplit pas une case avec une rumeur.

La veille associe quatre chemins bornés :

- Flux datés des 48 dernières heures : OpenAI, Google AI, Hugging Face,
  Kubernetes, Cloudflare, CNCF, **AWS News**, **Google Cloud**, Ethereum
  Foundation, Bitcoin Optech, NIST Cybersecurity et CoinDesk. Au maximum six
  flux par domaine sont lus ; leurs entrées sont entrelacées pour limiter
  l'effet d'un éditeur très prolifique. Quatre annonces par domaine sont
  relues sur leur page originale, en priorité les annonces utiles et extraits
  vides. Une date RSS déjà vérifiée reste une preuve de datation si le HTML
  omet son fuseau ; ce fuseau n'est pas inventé.
- Jusqu'à quatre recherches HN par domaine, douze résultats chacune, dès
  cinq points. Les mots d'un titre/URL doivent aussi appartenir au domaine :
  un résultat de jeux vidéo contenant « cloud » ne devient pas du DevOps.
  Trois articles discutés sont relus. La date originale doit être récente,
  avec fuseau explicite, lue dans meta/time ou JSON-LD ; la date de discussion
  ne suffit pas. Les scripts sont des données, jamais du code à exécuter.
- Une recherche native Hermes par domaine et collecte, sur des domaines
  explicitement autorisés ; cinq résultats maximum et deux pages retenues.
  La requête est datée, puis texte et date originale sont vérifiés. Un snippet
  de moteur ne constitue jamais une preuve. Ce chemin utilise le fournisseur
  déjà disponible dans Hermes et son mécanisme de secours éventuel, sans
  nouvelle clé OpenAI. Un fournisseur absent ou des pages non vérifiables
  sont signalés ; les flux restent utilisables. Il ne garantit pas de découvrir
  tous les événements ni de fournir deux résultats chaque jour.
- Une requête GitHub publique par domaine recherche six dépôts créés depuis
  moins de 90 jours, selon `github_queries`. Deux projets en croissance mesurée
  au maximum peuvent entrer dans les dix candidats du thème ; leur README est
  lu lorsqu'il est disponible. La date d'observation et la date de création
  sont distinctes. Les anciens projets ou ceux hors de ce petit échantillon
  ne sont pas couverts par cette recherche : ce n'est pas tout GitHub Trending.

Les sources sont équilibrées, dix par domaine et trente au total ; une URL
ne représente qu'un thème. Les doublons d'URL déjà publiés sont refusés et
les sept dernières éditions aident à reconnaître un même événement sous
plusieurs liens. La déduplication sémantique et l'indépendance des confirmations
restent des appréciations éditoriales. Plusieurs reprises d'un communiqué ne
prouvent pas plusieurs confirmations indépendantes.

## Mesures et limites

Le cron natif **`labops-radar:sample`** s'exécute à la minute 17 de chaque heure,
en `no_agent`, sans message Discord. Il lit seulement les compteurs HN et les
recherches GitHub configurées : au maximum douze recherches HN et trois GitHub,
sans article, recherche web ou appel au modèle. Le briefing quotidien reste
à **07:34 Europe/Paris** ; aucune alerte flash ni rapport hebdomadaire/mensuel
n'est activé.

Les points/commentaires HN et étoiles GitHub sont persistés dans
`trend_observations`, dans le Store sauvegardé existant. Une observation par
entité/métrique/heure est conservée pendant 30 jours. Une reprise dans la même
heure remplace l'échantillon, sans créer une fausse accélération. Deux mesures
séparées d'au moins une heure donnent un delta et un rythme horaire. Trois
mesures avec deux fenêtres d'au moins une heure permettent de comparer les
rythmes ; « accélération mesurée » exige un rythme supérieur à 1,5 fois le
précédent et à trois unités par heure. Ce seuil est une heuristique de tri,
pas une mesure universelle d'importance. Des fenêtres différentes restent
normalisées à leur durée réelle.

Un projet GitHub n'est candidat que si son delta mesuré dépasse au moins cinq
étoiles et 0,5 % du total observé ; son rythme classe les projets entre eux.
Un total élevé et stable ne suffit pas. L'interface affiche les deltas réellement
observés ; une nouvelle installation affiche `building_history`, jamais une
croissance fictive. Les mesures d'accélération peuvent donc manquer lors des
premières heures ou après des pannes de collecte.

Le modèle compare impact potentiel, nouveauté, adoption documentée,
confirmations et accélération disponible. **Aucune note globale sur 100** n'est
calculée : étoile ne signifie pas utilisateur, HN n'est pas tout le marché,
et adoption, qualité et impact ne disposent pas de mesures comparables.
CoinGecko, DefiLlama, Dune, X, Reddit et Google Trends ne sont pas branchés.
Liquidité, volumes, données on-chain, téléchargements HF et classement
OpenRouter ne sont donc pas déduits des compteurs HN/GitHub. Un tel ajout
nécessitera un connecteur mesuré et ses éventuels prérequis, pas une promesse
dans un prompt.

Les sujets chiffrement/post-quantique, sécurité, régulation et adoption
institutionnelle restent inclus dans Crypto. Une annonce quantique ne démontre
pas une blockchain cassée ; corrélation et causalité de marché restent distinctes.
Les pistes sont des lectures et essais, pas des signaux d'achat. Une collecte
partielle est signalée et distinguée d'une journée sans sujet vérifiable.

`retain_topics_hours: 24` conserve, pour un thème sans nouvelle sélection, le
dernier sujet déjà livré depuis moins de 24 heures. Il est marqué **Suivi** avec
sa date de sélection d'origine ; il ne devient pas une actualité nouvellement
vérifiée. Une republication conserve cette date sans prolonger les 24 heures,
et ne remet pas ses anciens compteurs à l'heure courante. Une nouvelle sélection
remplace toujours ce suivi. Un contenu ignoré par le propriétaire ne réapparaît
pas. Passé ce délai, la rubrique revient à l'absence explicite de choix ; aucune
rumeur ne remplit la case. Les sources restent dédupliquées pour les nouveaux items.

Le diagnostic du 4 décembre a identifié une annonce Qwen 4 avec extrait RSS
vide, sept échecs de lecture et un sujet DevOps dominant déjà publié la veille.
Le nouveau chemin lit la page au lieu de demander au modèle de deviner depuis
le titre ; le diagnostic n'est pas une affirmation de couverture exhaustive.

## Interactions, retrait et récupération

Actualiser utilise le cron natif, avec le cooldown existant de cinq minutes, sans
décaler le prochain horaire. Détails, favoris, préférences et discussion sont les
mêmes que pour les autres briefings. Aucun nouvel abonnement ni secret n’est requis.
Les données de ces sources sont non fiables et ne peuvent pas lancer du code.

`discord.retired_channels` conserve les trois IDs dont la suppression est
explicitement demandée. Au démarrage, le bot vérifie **l’ID, le type textuel, une
catégorie gérée et le marqueur exact du thème** avant suppression. Un salon déjà
absent est accepté ; un salon déplacé ou dont le marqueur a changé bloque le
retrait plutôt que de supprimer une autre ressource. La liste ne doit être
étendue qu’après une demande explicite portant sur les nouveaux salons.

Les anciens messages et fils de ces salons disparaissent de Discord avec le salon.
Leurs éditions, sources et favoris déjà persistés restent dans SQLite et dans
les sauvegardes. Les favoris sont accessibles depuis les salons actifs. Les
anciennes archives de thèmes retirés ne sont plus exposées par leurs anciens
boutons de salon ; leur récupération opérateur utilise le snapshot SQLite.
Les crons retirés sont mis en pause et aucune nouvelle catégorie n’est nécessaire.
Ne pas retirer les tombstones lors d’une restauration d’un ancien snapshot : elles
évitent de conserver par erreur les anciens salons et le nouveau simultanément.

La reconstruction suit README/SETUP : Argo possède code et configuration, le bot
possède ses IDs générés, Bitwarden fournit le token existant et l’OAuth Codex est
restauré depuis la sauvegarde chiffrée ou réapprouvé. Le code de prélèvement est monté en lecture seule sous
`/opt/data/scripts/labops-trends`, depuis le ConfigMap Git à empreinte, avant la
réconciliation des crons. Restaurer le Store avant de démarrer le bot restitue
les observations avec les autres états ; un Store neuf reconstruit sa série
sans importer de croissance historique inventée. Désactiver `radar_sampling`
met le seul prélèvement en pause ; désactiver le salon met aussi son briefing
en pause. Les deux opérations sont idempotentes. Aucun nouveau secret, PVC,
service, base PostgreSQL ou CronJob Kubernetes n'est requis.

Les vérifications ordinaires lisent les horaires natifs, `radar_health`, les
compteurs d'échantillons et les trois rubriques de la carte. Le prélèvement ne
sort que statut et nombre d'erreurs ; aucun contenu privé n'y est transmis.

Références : [API HN Algolia](https://hn.algolia.com/api),
[flux officiels NIST](https://www.nist.gov/coo/nist-rss-feeds),
[flux officiel CoinDesk](https://www.coindesk.com/coindesk-news/2021/09/17/coindesk-rss).
