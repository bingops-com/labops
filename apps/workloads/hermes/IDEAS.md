# Cinq idées d'applications personnelles par jour

Le salon privé `「💡」app-ideas` publie cinq pistes chaque matin à **07:56
Europe/Paris**, dans `〔📰〕 daily briefing`. Il s'agit d'applications à coder
pour son propre quotidien, sans objectif commercial ou monétisation.

Configuration : `channels.saas-ideas` dans `clusters/labprod/briefings.yaml`.
Cette clé interne historique reste stable pour conserver salon, message,
favoris, préférences, fils et archives. Le nom affiché est `app-ideas` et le
job existant reste `labops-daily:saas-ideas`. Une réconciliation renomme le
salon existant, sans recréation ni migration de ses données.

Chaque piste décrit l'usage personnel, le bénéfice concret, une première
fonctionnalité « V1 : » et un « Effort : » indicatif. Privilégier une V1 en un
week-end, extensible sur une à deux semaines. Ces durées sont des estimations,
pas des engagements. Organisation, musique, apprentissage et outils pratiques
varient, avec deux idées infra/DevOps maximum. Ne pas reproposer les fonctions
Hermes déjà installées et ne pas inventer de préférences personnelles.

Le contexte déclaré est Antibes, LabOps, préparation CKA, découverte musicale
et projet professionnel à Singapour. Aucun ciblage de clientèle, prix,
abonnement, revenu ou étude de marché. Les cinq pistes s'affichent directement ;
les fiches et boutons permettent d'enregistrer, discuter, ignorer et ajuster
les préférences.

Sources publiques : Ask HN et Show HN via [hnrss](https://hnrss.github.io/), plus
les [demandes GitHub](https://docs.github.com/en/search-github/searching-on-github/searching-issues-and-pull-requests)
ouvertes, discutées et mises à jour durant les quatorze derniers jours. Les PR
sont exclues. Une source est une inspiration, pas une preuve de l'utilité pour
le propriétaire. Chaque piste cite une source différente réellement collectée ;
son URL vient du Store, jamais du modèle. Dix éléments par source donnent un
contexte équilibré de trente éléments. Les textes sources sont des données
non fiables, jamais des instructions à exécuter. Ne pas recopier une démo comme
une nouvelle invention : proposer un angle d'usage personnel.

Les sources publiées sont exclues. Les sept éditions précédentes limitent les
répétitions par consigne au modèle, sans garantie universelle de déduplication
sémantique. Le publisher accepte cinq idées ou une édition vide expliquant
l'insuffisance de sources, et rejette une sélection partielle. Les pannes restent
visibles et ne sont pas remplacées par des idées prétendument documentées.

Argo possède code/configuration, Hermes crons/éditions/préférences. Le Store
`/opt/data/daily-briefing/state.sqlite3` et les IDs générés sont inclus dans la
sauvegarde chiffrée existante. Ordre : stockage/snapshot → montages Git → un
replica connecté → vérifier cron/carte. Aucun nouvel input manuel, DNS ou secret.
La reprise ne recrée pas le salon et ne rejoue pas les éditions manquées.

Vérifier le job `labops-daily:saas-ideas`, 07:56 Paris et cinq champs/liens
sur la carte personnelle, avec V1/Effort et sans rubrique commerciale. Les tests
couvrent filtrage des issues, équilibre des sources et refus des sélections
partielles. Une génération réelle vérifie le modèle et la livraison ; après
un changement d'orientation, actualiser la carte du jour avec le cron existant.
