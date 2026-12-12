output "site_url" {
  description = "The test site (ready about 20 minutes after the first apply)"
  value       = "https://${local.hostname}/app/"
}

output "site_address" {
  description = "The server's fixed public address"
  value       = aws_eip.site.public_ip
}

output "dns_record" {
  description = "The site's DNS record, and whether you must create it yourself"
  value = (
    var.site_hostname == "" ? "none: the sslip.io name needs no DNS record" :
    var.dns_zone != "" ? "created in Route 53: ${var.site_hostname}  A  ${aws_eip.site.public_ip}" :
    "create at your DNS host: ${var.site_hostname}  A  ${aws_eip.site.public_ip}  (TTL 300)"
  )
}

output "dns_nameservers" {
  description = "With dns_zone set: the nameservers to enter at the domain's registrar (Squarespace)"
  value       = var.dns_zone != "" ? aws_route53_zone.domain[0].name_servers : []
}

output "site_user" {
  value = var.site_user
}

output "site_password" {
  description = "terraform output -raw site_password"
  value       = random_password.site.result
  sensitive   = true
}

output "instance_id" {
  description = "For Session Manager, stop/start and updates"
  value       = aws_instance.server.id
}

output "source_bucket" {
  value = aws_s3_bucket.source.id
}
