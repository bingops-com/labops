> Désactivé le 30 décembre 2026 à la demande du propriétaire. Les salons et
> tâches associés sont retirés ; voir README.md pour la configuration active.

# Vide-tête personnel

Écrire dans le salon privé `「🧠」vide-tete`, sous `〔📰〕 daily briefing`, sans
mentionner le bot. Un message texte (4 000 caractères maximum) correspond à une
entrée : « Acheter des piles », « Idée : tester cette app », « Rappelle-moi demain
à 09:00 de répondre ». Une demande de liste ne crée pas de tâche. Les liens sont
du texte ; pièces jointes et vocaux ne sont pas téléchargés.

## Fonctionnement

Le listener contrôle serveur, propriétaire, salon et auteur humain. Il stocke
le message avant 📥. L'ID Discord rend la capture idempotente. Au démarrage,
les cinquante derniers messages sont parcourus pour récupérer une interruption
courte ; ce n'est pas une importation complète de l'historique.

Un job Hermes ponctuel utilise uniquement `inbox_context` et `inbox_apply` pour
classer l'entrée avec le modèle Codex connecté. Le texte, sa date et un contexte
borné de tâches sont transmis à ce fournisseur, comme une conversation privée :
ne pas utiliser ce salon comme coffre à credentials. L'agent conserve la tâche,
l'idée ou le rappel ; il n'exécute jamais le contenu, ne visite pas ses liens et
n'accède ni au shell, aux mails ni aux outils LabOps. Les outils sont bornés au
message et à sa tentative courante. Un hook natif `pre_gateway_dispatch` évite
une deuxième réponse générale dans ce salon, sans modifier les adapters ni les
autres conversations. ✅ confirme le classement.

Une tâche peut avoir une échéance sans heure. Un rappel exige date et heure
explicites. Les ambiguïtés ou demandes de récurrence demandent une précision ;
cette version ne crée pas de rappels récurrents. Une réponse peut résoudre
l'entrée d'origine sans la dupliquer. Les délais relatifs partent de la capture,
même si le classement est retardé. Priorité 2 par défaut, urgence seulement si
explicitement demandée. Si un job échoue ou manque après restauration, le texte
reste enregistré ; **Relancer** réessaie uniquement ces entrées avec une nouvelle
tentative. Aucun retry en boucle ni écrasement par un ancien agent.

## Tableau et rappels

Un tableau permanent montre trois priorités maximum, prises parmi les tâches
ouvertes sans date ou arrivées à échéance. Les idées et tâches futures restent
accessibles. Le menu ouvre les détails et les boutons :

- **Fait** termine sans supprimer et annule les rappels ; le clic est idempotent.
- **Reporter** propose demain, dans trois jours ou une semaine, en conservant
  l'heure de Paris d'un éventuel rappel.
- **Rappeler** demande une date (`demain`, `aujourd'hui`, `JJ/MM/AAAA` ou
  `AAAA-MM-JJ`) et une heure `HH:MM`. Les dates passées et heures ambiguës ou
  inexistantes lors des changements d'heure sont rejetées.
- **Tout voir**, **Idées** et **Terminés** sont paginés à quinze entrées par page.

Tous les callbacks vérifient propriétaire/serveur. Le salon utilise des
overwrites @everyone/propriétaire/bot ; les administrateurs conservent leurs
privilèges Discord habituels. Le tableau est actualisé après changement et au
changement de date Europe/Paris.

Le cron natif `labops-inbox:reminders` exécute un script `no_agent` chaque minute.
Aucun modèle n'intervient dans la notification d'un rappel enregistré. Charge
et pannes peuvent retarder une livraison : ce n'est pas une alarme à la seconde.
Le tick attend le heartbeat Discord. Après absence, les rappels encore ouverts
sont regroupés à la reprise. Échéance et outbox sont modifiées atomiquement.
Un tick répété ne double pas les notifications ; un rappel terminé/reprogrammé
rend caduque son ancienne notification. Le worker récupère un envoi interrompu
par marqueur parmi les cinquante derniers messages, une récupération bornée.

## Configuration et reconstruction

`personal_inbox` dans `clusters/labprod/briefings.yaml` possède activation/nom.
Argo monte le ConfigMap Git à empreinte en lecture seule sous le plugin et sous
`/opt/data/scripts/labops-inbox`, chemin imposé par le garde natif des scripts.
Désactiver met en pause tick et classements planifiés, sans supprimer données ou
salon ; le hook ne consomme alors plus les messages.

`/opt/data/inbox/state.sqlite3`, mode `0600`, contient textes, entrées, tentatives,
outbox et ID du tableau. L'ID de salon est généré dans le Store principal. Ces
bases sont couvertes par les snapshots SQLite et archives chiffrées existants.
Les entrées terminées sont conservées sans expiration. Aucun secret indépendant.

Ordre : stockage et restauration du snapshot Hermes → montages Git/scripts →
OAuth Codex et Discord existants → un replica → vérification d'`inbox_health`.
Argo possède code/configuration, Hermes possède état/crons, le propriétaire le
contenu. Ne pas réactiver une instance peuplée sans restaurer son état : les
anciens messages Discord ne prouvent pas qu'une tâche était terminée. Les Jobs
manquants restent récupérables via Relancer. Les vérifications ordinaires lisent
compteurs de santé et états des jobs, jamais les notes ou credentials. Les tests
utilisent des textes fictifs et couvrent autorisation, déduplication, dates/DST,
clarification, rappels reportés/terminés et reprise des jobs.

## Preuve de mise en service

Le 3 décembre 2026, une entrée synthétique a été classée par le véritable agent
Codex via ses outils bornés. L'échéance calculée était à 120 secondes de la
capture ; le cron natif a produit l'outbox et le message Discord a été vérifié
par REST. Les deux messages et les lignes de fixture ont ensuite été retirés,
sans laisser de tâche de test dans le tableau. La capture d'un véritable message
humain est couverte par les tests du listener, pas par cette fixture opérateur.
