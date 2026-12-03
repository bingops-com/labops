# Trends — les événements à ne pas rater

Un seul salon privé `「🔥」trends` remplace ai-news et devops-news. Son briefing
quotidien est prévu à **07:34 Europe/Paris** : au maximum **un événement IA,
un DevOps et un Crypto**, présentés dans cet ordre sur une carte permanente.
Le salon cka-training et son cron sont retirés à la demande du propriétaire.

## Sélection

La configuration centrale est `channels.trends` dans `clusters/labprod/briefings.yaml`.
Elle définit les instructions éditoriales et les sources : OpenAI, Google AI,
Hugging Face, Kubernetes, Cloudflare, CNCF, Ethereum Foundation, Bitcoin Optech,
NIST Cybersecurity et CoinDesk. Ces flux publics ont été lus sans authentification
lors de la préparation ; leur disponibilité future n’est pas garantie.

Le collecteur conserve seulement les publications datées des **48 dernières heures**,
sans date absente ni date future de plus de quinze minutes. Jusqu’à deux recherches
HN par thème ajoutent des discussions dépassant 29 points, avec les nombres de
points et commentaires réellement fournis par Algolia. Au maximum trois articles
discutés sont relus par thème. Un titre seul sans texte d’article accessible n’est
pas ajouté comme candidat. Les annonces issues des flux ne nécessitent aucun
score de popularité pour être éligibles.
Pour un article découvert par HN, sa date originale doit aussi être lisible dans
ses métadonnées et récente : la date de discussion n’est pas sa date de publication.

La liste transmise au modèle est équilibrée, dix sources au maximum par thème
et trente au total ; une URL ne représente qu’un seul thème. Les signaux servent
de contexte éditorial, pas de verdict automatique. Le modèle compare portée,
nouveauté, impact concret, preuves et résonance, puis retient l’événement le plus
significatif. Cette appréciation reste éditoriale ; elle n’est ni exhaustive ni
une garantie de repérer tous les mouvements d’un marché.

Les communications sur le chiffrement, la cryptographie post-quantique et la
sécurité sont explicitement incluses dans Crypto, avec protocoles, incidents,
régulation et adoption. Il faut distinguer démonstration technique, calendrier
annoncé et conséquences hypothétiques. La sélection ne déduit ni baisse/hausse
de prix ni causalité boursière d’un titre ou de sa popularité. Elle n’émet aucun
conseil de transaction et ne cherche pas à provoquer du FOMO.

Chaque rubrique contient le fait, pourquoi il compte, sa nuance principale,
le lien source et, lorsqu’il existe, le lien vers la discussion HN mesurée.
L’application impose au plus un item par thème, à partir du thème du collecteur.
La popularité HN reflète cette communauté uniquement ; ce n’est pas une mesure de
X, des marchés ou de toutes les communautés crypto. Une source publicitaire ou
une opinion populaire n’est pas, à elle seule, une information majeure.

En l’absence d’événement assez important, la rubrique l’indique ; aucun quota
n’est rempli avec une petite release. Si une source échoue, la collecte partielle
est signalée et l’absence de sélection est distinguée de l’absence de nouvelles.
Les doublons d’URL déjà publiés sont refusés ; les sept dernières éditions aident
le modèle à éviter un même événement sous plusieurs liens. Ce dernier contrôle
est éditorial, sans garantie parfaite de déduplication sémantique.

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
restauré depuis la sauvegarde chiffrée ou réapprouvé. Les vérifications ordinaires
lisent uniquement les noms de salons, horaires natifs et champs de la carte.

Références : [API HN Algolia](https://hn.algolia.com/api),
[flux officiels NIST](https://www.nist.gov/coo/nist-rss-feeds),
[flux officiel CoinDesk](https://www.coindesk.com/coindesk-news/2021/09/17/coindesk-rss).
