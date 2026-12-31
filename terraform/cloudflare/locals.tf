locals {
  zone_ids = {
    "bingops" = var.cloudflare_bingops_zone_id
    "lab"     = var.cloudflare_lab_zone_id
  }

  zone_domains = {
    "bingops" = "bingops.com"
    "lab"     = "lab.bingo"
  }

  lab_tunnel_hostnames = toset([
    "lab.bingo",
    "auth.lab.bingo",
    "convert.lab.bingo",
    "images.lab.bingo",
    "notes.lab.bingo",
    "portfolio.lab.bingo",
    "rom-requests.lab.bingo",
    "rom.lab.bingo",
    "slots.lab.bingo",
    "games.lab.bingo",
    "kubequest.lab.bingo",
    "cka.lab.bingo", # Retained only for the permanent redirect.
    "status.lab.bingo",
  ])

  tunnels_with_secrets = {
    for idx, tunnel in var.tunnels : tunnel.name => {
      name      = tunnel.name
      secret    = tunnel.secret != null ? tunnel.secret : random_password.tunnel_secret[idx].result
      hostnames = tunnel.hostnames
      zone_id   = local.zone_ids[tunnel.zone_name]
      zone_name = tunnel.zone_name
    }
  }
}
