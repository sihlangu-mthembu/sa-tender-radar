output "ask_url" {
  description = "Q&A agent endpoint (IAM-signed requests only)"
  value       = aws_lambda_function_url.ask.function_url
}

output "ml_bucket" {
  value = aws_s3_bucket.ml.id
}

output "sagemaker_role_arn" {
  value = aws_iam_role.sagemaker.arn
}

output "vector_bucket" {
  value = local.vector_store
}

output "model_package_group" {
  value = aws_sagemaker_model_package_group.category.model_package_group_name
}

output "guardrail_id" { value = aws_bedrock_guardrail.qa.guardrail_id }
output "guardrail_version" { value = aws_bedrock_guardrail_version.qa.version }
output "kb_role_arn" { value = aws_iam_role.kb.arn }
