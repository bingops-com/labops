# The existing LabOps provider credential also owns this personal portfolio zone.
data "cloudflare_zone" "portfolio" {
  name = "corentinguyon.com"
}

resource "cloudflare_record" "portfolio" {
  for_each = toset(["corentinguyon.com", "www.corentinguyon.com"])

  zone_id = data.cloudflare_zone.portfolio.id
  name    = each.value == "corentinguyon.com" ? "@" : "www"
  content = "${cloudflare_zero_trust_tunnel_cloudflared.tunnels[var.lab_tunnel_name].id}.cfargotunnel.com"
  type    = "CNAME"
  proxied = true
}
