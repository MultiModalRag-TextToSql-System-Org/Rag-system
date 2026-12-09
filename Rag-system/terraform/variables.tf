variable "project_name" {
  type    = string
  default = "multimodal-rag"
}

variable "environment" {
  type    = string
  default = "demo"
}

variable "aws_region" {
  type    = string
  default = "eu-north-1"
}

variable "vpc_cidr" {
  type    = string
  default = "10.0.0.0/16"
}


variable "enable_nat_gateway" {
  description = "Whether to provision a NAT Gateway"
  type        = bool
  default     = false
}

variable "enable_multi_az_rds" {
  type    = bool
  default = true
}

variable "enable_rds_read_replica" {
  type    = bool
  default = true
}

variable "enable_redis" {
  description = "Whether to provision ElastiCache Redis/Valkey"
  type        = bool
  default     = false
}

variable "enable_rabbitmq" {
  description = "Whether to provision Amazon MQ RabbitMQ"
  type        = bool
  default     = false
}

variable "broker_username" {
  type      = string
  sensitive = true
}

variable "broker_password" {
  type      = string
  sensitive = true
}
