# Cloudflare Tunnel dans labprod

Argo CD possède `cloudflare-tunnel-labprod` et le chart épinglé par
`bingops/kustomization.yaml`. Terraform possède les tunnels et les DNS publics :
voir le [runbook de reconstruction](../../docs/infrastructure/cloudflare.md).
Le Secret du tunnel reste fourni par son mapping Bitwarden existant ; ne pas
copier ses credentials dans Git ni créer un tunnel de dépannage parallèle.

`bingops/values.yaml` déclare les routes dans l'ordre de correspondance. Pour
`lab.bingo`, la regex ancrée `^/integrations/spotify/callback$` doit précéder la
route générale vers le Hub. Elle cible uniquement le listener OAuth du Service
`hermes-spotify.hermes:8790`. La route du Hub et les autres hôtes sont conservés.
Le checksum du chart provoque le rollout des deux répliques après un changement
de configuration ; aucun redémarrage manuel permanent n'est nécessaire.

Pour ce callback, restaurer d'abord Hermes et son Service, puis le routage.
L'Ingress Traefik exact couvre le split DNS sur le LAN ; cert-manager possède
son certificat. Les paramètres Spotify, la génération d'un lien de consentement
et les vérifications sans divulgation appartiennent au
[runbook Spotify](../workloads/hermes/SPOTIFY.md). Une requête HTTPS sur le callback
sans paramètres doit retourner 400 sans exposer de token. La racine `lab.bingo`
doit continuer à servir le Hub. Ne jamais journaliser de véritables URLs de
retour OAuth contenant un code.

Après rendu hors ligne du chart, vérifier l'ordre et l'ancrage des routes.
Après déploiement, vérifier les deux répliques disponibles et la réponse du
callback. Les permissions et sources de récupération du tunnel sont inchangées.
