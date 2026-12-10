terraform {
  required_version = ">= 1.9.0, < 2.0.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Recommended: remote, encrypted state (state contains generated secrets). Create the bucket
  # and lock table once, then uncomment and run `terraform init -migrate-state`.
  # backend "s3" {
  #   bucket         = "my-sentinel-tfstate"
  #   key            = "sentinel/demo/terraform.tfstate"
  #   region         = "us-east-1"
  #   encrypt        = true
  #   dynamodb_table = "my-sentinel-tflock"
  # }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = local.tags
  }
}
