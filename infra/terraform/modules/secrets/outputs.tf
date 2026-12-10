output "parameter_path" {
  description = "SSM path holding every secret, readable by the host role."
  value       = "/${var.prefix}"
}
