# Partial S3 backend config for the "production" state.
# Use: terraform init -backend-config=backends/production.hcl
bucket         = "wildframe-terraform-state"
key            = "production/terraform.tfstate"
region         = "us-east-1"
encrypt        = true
dynamodb_table = "terraform-locks"
