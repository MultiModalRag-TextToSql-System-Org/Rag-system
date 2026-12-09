variable "name_prefix" {
  type = string
}


variable "backend_image_uri" {
  type        = string
  description = "Full ECR image URI for the FastAPI backend"
}

variable "frontend_image_uri" {
  type        = string
  description = "Full ECR image URI for the frontend"
}

variable "aws_region" {
  type = string
}

variable "ecs_subnet_ids" {
  description = "Public subnet IDs for demo Fargate tasks; ingress remains restricted by security groups"
  type        = list(string)
}

variable "backend_security_group_id" {
  type = string
}

variable "frontend_security_group_id" {
  type = string
}

variable "backend_target_group_arn" {
  type = string
}

variable "frontend_target_group_arn" {
  type = string
}

variable "openai_api_key_arn" { type = string }
variable "cohere_api_key_arn" { type = string }
variable "jwt_secret_arn" { type = string }
variable "fernet_key_arn" { type = string }
variable "db_secret_arn" { type = string }
variable "db_endpoint" { type = string }
variable "db_port" { type = number }
variable "db_name" { type = string }
