variable "region" {
  type    = string
  default = "us-east-1"
}

variable "environment" {
  description = "Environment name; used in resource names and the SSM path /sentinel/<environment>."
  type        = string
  default     = "demo"
}

variable "domain" {
  description = "Public hostname for the console, e.g. sentinel.example.com. Its A record must point at the output public_ip."
  type        = string
}

variable "acme_email" {
  description = "Contact e-mail for Let's Encrypt."
  type        = string
}

variable "repo_url" {
  description = "Git URL of this repository, cloned by the host at boot."
  type        = string
}

variable "git_ref" {
  description = "Branch or tag to deploy."
  type        = string
  default     = "main"
}

variable "instance_type" {
  type    = string
  default = "t3.large"
}

variable "root_volume_gb" {
  type    = number
  default = 60
}

variable "ingress_cidrs" {
  description = "Who may reach the console. Default is the internet; narrow for a private demo."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "route53_zone_id" {
  description = "Hosted zone for var.domain. Leave empty to manage DNS elsewhere."
  type        = string
  default     = ""
}

variable "require_email_verification" {
  description = "Require e-mail verification at sign-up. Needs a working SMTP relay."
  type        = bool
  default     = false
}

variable "llm_provider" {
  description = "none | anthropic | openai | openai_compatible. 'none' disables AI features (they report 'disabled')."
  type        = string
  default     = "none"
  validation {
    condition     = contains(["none", "anthropic", "openai", "openai_compatible"], var.llm_provider)
    error_message = "llm_provider must be none, anthropic, openai or openai_compatible."
  }
}

variable "llm_model" {
  type    = string
  default = ""
}

variable "llm_base_url" {
  type    = string
  default = ""
}

variable "llm_api_key" {
  description = "LLM provider API key (stored as an SSM SecureString)."
  type        = string
  default     = ""
  sensitive   = true
}

variable "smtp_host" {
  description = "SMTP relay. The default sends to the bundled Mailpit container (mail is captured, not delivered)."
  type        = string
  default     = "mailpit"
}

variable "smtp_port" {
  type    = number
  default = 1025
}

variable "smtp_username" {
  type    = string
  default = ""
}

variable "smtp_password" {
  type      = string
  default   = ""
  sensitive = true
}

variable "smtp_starttls" {
  type    = bool
  default = false
}

variable "smtp_from" {
  type    = string
  default = "SENTINEL <no-reply@sentinel.local>"
}

variable "prometheus_retention" {
  type    = string
  default = "15d"
}

variable "extra_app_env" {
  description = "Additional non-secret SENTINEL_* settings (see docs/reference/ENVIRONMENT.md)."
  type        = map(string)
  default     = {}
}

variable "monthly_budget_usd" {
  type    = number
  default = 100
}

variable "budget_alert_email" {
  description = "Receives budget alerts. Empty disables the budget."
  type        = string
  default     = ""
}
