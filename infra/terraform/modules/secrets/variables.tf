variable "prefix" {
  description = "SSM parameter path prefix without leading slash, e.g. sentinel/demo."
  type        = string
}

variable "external_secrets" {
  description = "Secrets supplied by the operator (e.g. SENTINEL_LLM_API_KEY, SENTINEL_SMTP_PASSWORD). Empty strings are skipped."
  type        = map(string)
  default     = {}
  sensitive   = true
}

variable "tags" {
  type    = map(string)
  default = {}
}
