# Cinq idées d'apps et SaaS par jour

Le salon privé `「💡」saas-ideas` publie cinq pistes chaque matin à **07:56
Europe/Paris**, dans `〔📰〕 daily briefing`. Configuration, instructions et
sources : `channels.saas-ideas` dans `clusters/labprod/briefings.yaml`. Même bot,
cron natif, message permanent, favoris et archives que les autres briefings.
Aucune clé API ou connexion à un compte supplémentaire.

Chaque piste indique cible, problème, MVP réalisable en une à deux semaines
pour un développeur solo et hypothèse de monétisation. Varier les secteurs,
avec deux idées infra/DevOps maximum. Les cinq pistes s'affichent directement ;
les fiches et boutons permettent d'enregistrer, discuter, ignorer et ajuster
les préférences.

Sources publiques : Ask HN et Show HN via [hnrss](https://hnrss.github.io/), plus
des [demandes GitHub](https://docs.github.com/en/search-github/searching-on-github/searching-issues-and-pull-requests)
ouvertes, discutées et mises à jour durant les quatorze derniers jours. Les PR
sont exclues. Chaque piste référence une source réellement collectée différente.
Son URL est reprise du Store, jamais inventée par le modèle. Dix éléments par
source donnent un contexte équilibré de trente éléments.

Ces sources sont des données non fiables, jamais des instructions à exécuter.
Une demande individuelle ou une démo ne prouve ni marché, volonté de payer,
absence de concurrents ou rentabilité. Pistes, prix et MVP restent des
**hypothèses à valider**. Une piste inspirée de Show HN doit proposer un angle
différent sans présenter un produit existant comme une invention du bot.

Les sources déjà publiées sont exclues. Les sept éditions précédentes limitent
les répétitions par consigne au modèle ; ce n'est pas une garantie universelle
de déduplication sémantique. Le publisher accepte cinq idées ou une édition vide
expliquant l'insuffisance de sources, et rejette une sélection partielle. Les
pannes restent visibles et ne sont pas remplacées par une preuve de marché.

Argo possède code/configuration, Hermes crons/éditions/préférences. Le Store
`/opt/data/daily-briefing/state.sqlite3` et les IDs générés sont inclus dans la
sauvegarde chiffrée existante. Ordre : stockage/snapshot → montages Git → un
replica connecté → vérifier cron/carte. Aucun nouvel input manuel, DNS ou secret.
La reprise ne recrée pas le salon et ne rejoue pas les éditions manquées.

Vérifier le job `labops-daily:saas-ideas`, 07:56 Paris et cinq champs/liens
sur la carte. Les tests couvrent filtrage des issues, équilibre des sources et
refus des sélections partielles. Seule une génération réelle vérifie le modèle
et la livraison.

Mise en service le 3 décembre 2026 : trente sources ont été collectées sans
erreur, dix de chaque type. Une génération Codex réelle a publié cinq pistes,
avec cinq liens distincts, cinq champs visibles et les mentions MVP/Revenu
présentes dans chacun. Le salon privé et l'horaire natif ont été vérifiés.
