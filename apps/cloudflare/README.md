# Cloudflare Tunnel dans labprod

Argo CD possède `cloudflare-tunnel-labprod` et le chart épinglé par
`bingops/kustomization.yaml`. Terraform possède les tunnels et les DNS publics :
voir le [runbook de reconstruction](../../docs/infrastructure/cloudflare.md).
Le Secret du tunnel reste fourni par son mapping Bitwarden existant ; ne pas
copier ses credentials dans Git ni créer un tunnel de dépannage parallèle.

`bingops/values.yaml` déclare les routes dans l'ordre de correspondance.
`lab.bingo` cible le Hub. Le callback Spotify de Hermes est retiré depuis le
30 décembre 2026 avec la sélection musicale ; ne pas restaurer l'ancienne route
ni son Service/Ingress à partir d'un ancien export. Le consentement externe et
les anciennes données restent des états distincts, décrits dans le
[guide Spotify désactivé](../workloads/hermes/SPOTIFY.md).

Le checksum du chart provoque le rollout des deux répliques après un changement
de configuration. Après déploiement, vérifier les deux répliques disponibles,
l'absence de destination `hermes-spotify` dans la configuration active et la
réponse du Hub. Les DNS, le tunnel, ses permissions et ses sources de récupération
restent nécessaires et inchangés.
