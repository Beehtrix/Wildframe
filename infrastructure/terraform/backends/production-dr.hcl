# Partial S3 backend config for the production disaster-recovery stack
# (docs/runbooks/disaster-recovery.md): same code, deployed to dr_region, own state.
# Use: terraform init -backend-config=backends/production-dr.hcl
bucket         = "wildframe-terraform-state"
key            = "production-dr/terraform.tfstate"
region         = "us-east-1"
encrypt        = true
dynamodb_table = "terraform-locks"
