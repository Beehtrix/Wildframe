# Partial S3 backend config for the "staging" state.
# Use: terraform init -backend-config=backends/staging.hcl
bucket         = "wildframe-terraform-state"
key            = "staging/terraform.tfstate"
region         = "us-east-1"
encrypt        = true
dynamodb_table = "terraform-locks"
