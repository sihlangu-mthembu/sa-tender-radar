# Tender Radar on AWS: the Bedrock Q&A agent (Lambda), the SageMaker execution role, model registry,
# an artifacts bucket, and a budget alarm. Applied by .github/workflows/aws.yml through GitHub OIDC (no stored keys).
# The earlier collector, history API and RDS Q&A stack are deployed with AWS SAM (cloud/); this is the Terraform layer.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
  backend "s3" {} # bucket, key and region come from -backend-config in the workflow; S3-native locking
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "tender-radar", ManagedBy = "terraform" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account      = data.aws_caller_identity.me.account_id
  ml_bucket    = "tender-radar-ml-${local.account}"
  tenders_arn  = "arn:aws:dynamodb:${var.tenders_region}:${local.account}:table/${var.tenders_table}"
  vector_store = "tender-radar-vectors-${local.account}"
}

# ---------- artifacts: training data, models, Lambda package ----------
resource "aws_s3_bucket" "ml" {
  bucket        = local.ml_bucket
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "ml" {
  bucket                  = aws_s3_bucket.ml.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "ml" {
  bucket = aws_s3_bucket.ml.id
  rule {
    id     = "expire-old-runs"
    status = "Enabled"
    filter { prefix = "runs/" }
    expiration { days = 30 }
  }
}

# ---------- SageMaker ----------
resource "aws_iam_role" "sagemaker" {
  name = "tender-radar-sagemaker"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "sagemaker.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "sagemaker" {
  name = "tender-radar-sagemaker"
  role = aws_iam_role.sagemaker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:DeleteObject"],
      Resource = [aws_s3_bucket.ml.arn, "${aws_s3_bucket.ml.arn}/*"] },
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams",
      "cloudwatch:PutMetricData"], Resource = "*" },
      { Effect = "Allow", Action = ["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer",
      "ecr:BatchCheckLayerAvailability"], Resource = "*" },
      { Effect = "Allow", Action = ["sagemaker:*"], Resource = "*" },
      # Pipeline steps start training and processing jobs that run as this same role.
      { Effect = "Allow", Action = ["iam:PassRole"], Resource = aws_iam_role.sagemaker.arn,
      Condition = { StringEquals = { "iam:PassedToService" = "sagemaker.amazonaws.com" } } },
    ]
  })
}

resource "aws_sagemaker_model_package_group" "category" {
  model_package_group_name        = "tender-radar-category"
  model_package_group_description = "Predicts a tender's eTenders category from its text; registered only if it passes the evaluation gate"
}

# ---------- Bedrock Q&A agent (Strands) behind a Lambda function URL ----------
resource "aws_iam_role" "ask" {
  name = "tender-radar-ask-lambda"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "ask" {
  name = "tender-radar-ask"
  role = aws_iam_role.ask.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"], Resource = "*" },
      { Effect = "Allow", Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Converse",
      "bedrock:ConverseStream", "bedrock:ApplyGuardrail"], Resource = "*" },
      { Effect = "Allow", Action = ["s3vectors:QueryVectors", "s3vectors:GetVectors"], Resource = "*" },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"], Resource = local.tenders_arn },
    ]
  })
}

resource "aws_s3_object" "ask_package" {
  bucket = aws_s3_bucket.ml.id
  key    = "lambda/ask-${filesha256(var.lambda_zip)}.zip"
  source = var.lambda_zip
}

resource "aws_cloudwatch_log_group" "ask" {
  name              = "/aws/lambda/tender-radar-ask"
  retention_in_days = 14
}

resource "aws_lambda_function" "ask" {
  function_name    = "tender-radar-ask"
  role             = aws_iam_role.ask.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  s3_bucket        = aws_s3_object.ask_package.bucket
  s3_key           = aws_s3_object.ask_package.key
  source_code_hash = filebase64sha256(var.lambda_zip)
  timeout          = 90
  memory_size      = 1024
  environment {
    variables = {
      VECTOR_BUCKET  = local.vector_store
      VECTOR_INDEX   = var.vector_index
      MODEL_ID          = var.model_id
      EMBED_MODEL_ID    = var.embed_model_id
      GUARDRAIL_ID      = aws_bedrock_guardrail.qa.guardrail_id
      GUARDRAIL_VERSION = aws_bedrock_guardrail_version.qa.version
      TENDERS_TABLE  = var.tenders_table
      TENDERS_REGION = var.tenders_region
    }
  }
  depends_on = [aws_cloudwatch_log_group.ask]
}

# ---------- benchmark document reader (eTenders is reachable from AWS, not from GitHub's runners) ----------
resource "aws_iam_role" "prep" {
  name = "tender-radar-prep-lambda"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "prep" {
  name = "tender-radar-prep"
  role = aws_iam_role.prep.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"], Resource = "*" },
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.ml.arn}/prep/*" },
    ]
  })
}

resource "aws_s3_object" "prep_package" {
  bucket = aws_s3_bucket.ml.id
  key    = "lambda/prep-${filesha256(var.prep_zip)}.zip"
  source = var.prep_zip
}

resource "aws_cloudwatch_log_group" "prep" {
  name              = "/aws/lambda/tender-radar-prep"
  retention_in_days = 14
}

resource "aws_lambda_function" "prep" {
  function_name    = "tender-radar-prep"
  role             = aws_iam_role.prep.arn
  runtime          = "python3.12"
  handler          = "prep_handler.handler"
  s3_bucket        = aws_s3_object.prep_package.bucket
  s3_key           = aws_s3_object.prep_package.key
  source_code_hash = filebase64sha256(var.prep_zip)
  timeout          = 900
  memory_size      = 2048
  depends_on       = [aws_cloudwatch_log_group.prep]
}

# Prompt attacks blocked on the way in; contact emails and phone numbers masked on the way out.
resource "aws_bedrock_guardrail" "qa" {
  name                      = "tender-radar-qa"
  description               = "Tender Q&A agent: block prompt attacks, mask emails and phone numbers"
  blocked_input_messaging   = "I can only answer questions about tenders."
  blocked_outputs_messaging = "I can't share that."
  content_policy_config {
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE"
    }
  }
  sensitive_information_policy_config {
    pii_entities_config {
      type   = "EMAIL"
      action = "ANONYMIZE"
    }
    pii_entities_config {
      type   = "PHONE"
      action = "ANONYMIZE"
    }
  }
}

resource "aws_bedrock_guardrail_version" "qa" {
  guardrail_arn = aws_bedrock_guardrail.qa.guardrail_arn
  description   = "Deployed by Terraform"
  lifecycle { replace_triggered_by = [aws_bedrock_guardrail.qa] }
}

# ---------- managed Bedrock Knowledge Base, compared with the hand-built retrieval ----------
resource "aws_iam_role" "kb" {
  name = "tender-radar-kb"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "bedrock.amazonaws.com" }, Action = "sts:AssumeRole",
    Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.me.account_id } } }]
  })
}

resource "aws_iam_role_policy" "kb" {
  name = "tender-radar-kb"
  role = aws_iam_role.kb.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = "arn:aws:bedrock:${var.region}::foundation-model/${var.embed_model_id}" },
      { Effect = "Allow", Action = ["s3:GetObject", "s3:ListBucket"], Resource = [aws_s3_bucket.ml.arn, "${aws_s3_bucket.ml.arn}/kb/*"] },
      { Effect = "Allow", Action = ["s3vectors:PutVectors", "s3vectors:GetVectors", "s3vectors:QueryVectors", "s3vectors:DeleteVectors",
      "s3vectors:GetIndex"], Resource = "*" },
    ]
  })
}

# IAM-signed callers only: a public URL would let anyone spend Bedrock credits.
resource "aws_lambda_function_url" "ask" {
  function_name      = aws_lambda_function.ask.function_name
  authorization_type = "AWS_IAM"
}

# ---------- cost guardrail ----------
data "aws_ssm_parameter" "budget_email" {
  name = "/tender-radar/budget-email"
}

resource "aws_budgets_budget" "monthly" {
  name         = "tender-radar-monthly"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 50
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [data.aws_ssm_parameter.budget_email.value]
  }
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [data.aws_ssm_parameter.budget_email.value]
  }
}
