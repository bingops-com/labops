resource "cloudflare_record" "tunnel_routes" {
  for_each = {
    for pair in flatten([
      for tunnel_name, tunnel in local.tunnels_with_secrets : [
        for hostname in tunnel.hostnames : {
          tunnel_name = tunnel_name
          hostname    = hostname
          zone_id     = tunnel.zone_id
          domain      = local.zone_domains[tunnel.zone_name]
        }
      ]
    ]) : "${pair.tunnel_name}-${trimsuffix(pair.hostname, ".${local.zone_domains[local.tunnels_with_secrets[pair.tunnel_name].zone_name]}") == "" ? "@" : trimsuffix(pair.hostname, ".${local.zone_domains[local.tunnels_with_secrets[pair.tunnel_name].zone_name]}")}" => pair
  }

  zone_id = each.value.zone_id
  name    = trimsuffix(each.value.hostname, ".${local.zone_domains[local.tunnels_with_secrets[each.value.tunnel_name].zone_name]}") == "" ? "@" : trimsuffix(each.value.hostname, ".${local.zone_domains[local.tunnels_with_secrets[each.value.tunnel_name].zone_name]}")
  content = "${cloudflare_zero_trust_tunnel_cloudflared.tunnels[each.value.tunnel_name].id}.cfargotunnel.com"
  type    = "CNAME"
  proxied = true
}

resource "cloudflare_record" "lab_tunnel_routes" {
  for_each = local.lab_tunnel_hostnames

  zone_id = var.cloudflare_lab_zone_id
  name    = each.value == "lab.bingo" ? "@" : trimsuffix(each.value, ".lab.bingo")
  content = "${cloudflare_zero_trust_tunnel_cloudflared.tunnels[var.lab_tunnel_name].id}.cfargotunnel.com"
  type    = "CNAME"
  proxied = true
}

# Per-instance names share the GaaS endpoint, with distinct allocated UDP ports.
# This record contains no IP and survives gateway release. GaaS owns play's A.
resource "cloudflare_record" "lobby_instances" {
  zone_id = var.cloudflare_lab_zone_id
  name    = "*.play"
  content = "play.lab.bingo"
  type    = "CNAME"
  ttl     = 60
  proxied = false
}
