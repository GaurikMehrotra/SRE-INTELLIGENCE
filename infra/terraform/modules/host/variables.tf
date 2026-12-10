variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_id" {
  type = string
}

variable "instance_type" {
  description = "EC2 instance type. The full stack (app, observability, demo services) needs ~6-7 GiB RAM."
  type        = string
  default     = "t3.large"
}

variable "root_volume_gb" {
  type    = number
  default = 60
}

variable "swap_gb" {
  type    = number
  default = 4
}

variable "ingress_cidrs" {
  description = "CIDRs allowed to reach ports 80/443. Narrow this for a private demo."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "ssm_path" {
  description = "SSM path (leading slash) containing the secrets, e.g. /sentinel/demo."
  type        = string
}

variable "repo_url" {
  description = "Git URL the host clones (must be reachable without credentials, or use a deploy key baked into an AMI)."
  type        = string
}

variable "git_ref" {
  description = "Branch or tag to deploy."
  type        = string
}

variable "app_env" {
  description = "Non-secret environment values appended to .env.production (must not contain single quotes)."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for v in values(var.app_env) : !strcontains(v, "'")])
    error_message = "app_env values must not contain single quotes."
  }
}

variable "snapshot_retention_days" {
  type    = number
  default = 7
}

variable "tags" {
  type    = map(string)
  default = {}
}
