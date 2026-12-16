# Partial S3 backend config for the "development" state.
# Use: terraform init -backend-config=backends/development.hcl
bucket         = "wildframe-terraform-state"
key            = "development/terraform.tfstate"
region         = "us-east-1"
encrypt        = true
dynamodb_table = "terraform-locks"
