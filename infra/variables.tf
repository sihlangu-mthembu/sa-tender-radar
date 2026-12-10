variable "region" {
  description = "Region for Bedrock, S3 Vectors and SageMaker"
  type        = string
  default     = "eu-north-1"
}

variable "tenders_region" {
  description = "Region of the existing DynamoDB tenders table (deployed with SAM)"
  type        = string
  default     = "eu-north-1"
}

variable "tenders_table" {
  type    = string
  default = "tender-radar-tenders"
}

variable "lambda_zip" {
  description = "Path to the Q&A agent package, built by the workflow"
  type        = string
  default     = "../build/ask.zip"
}

variable "prep_zip" {
  description = "Path to the benchmark document reader package, built by the workflow"
  type        = string
  default     = "../build/prep.zip"
}

variable "vector_index" {
  type    = string
  default = "tender-docs"
}

variable "model_id" {
  description = "Bedrock model for answers (EU cross-region inference profile)"
  type        = string
  default     = "eu.amazon.nova-lite-v1:0"
}

variable "embed_model_id" {
  type    = string
  default = "amazon.titan-embed-text-v2:0"
}

variable "monthly_budget_usd" {
  description = "Budget alarm: email at 50% actual and 100% forecast"
  type        = string
  default     = "5"
}
