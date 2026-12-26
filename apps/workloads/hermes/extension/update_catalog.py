"""Trusted, non-secret write boundary shared by Discord and the CI executor."""
import re

CATALOG = {
    'traefik': ('traefik/traefik-helm-chart','v','apps/gitops/clusters/labprod/traefik.yaml','traefik-labprod'),
    'cert-manager': ('cert-manager/cert-manager','','apps/gitops/clusters/labprod/cert-manager.yaml','cert-manager-labprod'),
    'cloudnative-pg': ('cloudnative-pg/charts','cloudnative-pg-v','apps/gitops/clusters/labprod/cloudnative-pg.yaml','cloudnative-pg-labprod'),
    'monitoring': ('prometheus-community/helm-charts','kube-prometheus-stack-','apps/gitops/clusters/labprod/monitoring.yaml','monitoring-labprod'),
    'authentik': ('goauthentik/helm','authentik-','apps/gitops/clusters/labprod/authentik.yaml','authentik-labprod'),
    'bitwarden-secrets-manager': ('bitwarden/helm-charts','sm-operator-','apps/gitops/clusters/labprod/bitwarden-secrets-manager.yaml','bitwarden-secrets-manager-labprod'),
}


def version(value):
    match=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)',str(value))
    if not match:raise ValueError('Only exact stable semantic versions are eligible')
    return tuple(map(int,match.groups()))


def eligibility(before,after):
    try:old,new=version(before),version(after)
    except ValueError:return 'unsupported_version'
    if new==old:return 'already_declared'
    if new<old:return 'outdated_proposal'
    if new[0]!=old[0]:return 'major_review'
    return 'eligible'


def validate_items(items):
    if not isinstance(items,list) or not 1<=len(items)<=5:raise ValueError('Select one to five dependencies')
    seen=set()
    for item in items:
        key=item['component']
        if key not in CATALOG or key in seen:raise ValueError('Unsupported or duplicate dependency')
        seen.add(key)
        before,after=version(item['before']),version(item['after'])
        if after<=before or after[0]!=before[0]:raise ValueError('Only strictly newer patch/minor versions are eligible; major upgrades need their reviewed procedure')
    return items
