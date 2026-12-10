output "public_ip" {
  description = "Point the domain's A record here (done automatically when route53_zone_id is set)."
  value       = module.host.public_ip
}

output "instance_id" {
  description = "Use with: aws ssm start-session --target <id>"
  value       = module.host.instance_id
}

output "url" {
  value = "https://${var.domain}"
}

output "ssm_secret_path" {
  value = module.secrets.parameter_path
}
