variable "name_prefix" {
  type = string
}

variable "private_app_subnet_ids" {
  type = list(string)
}

variable "rabbitmq_security_group_id" {
  type = string
}

variable "instance_type" {
  type    = string
  default = "mq.m7g.medium"
}

variable "engine_version" {
  type    = string
  default = "4.3"
}

variable "broker_username" {
  type      = string
  sensitive = true
  default   = null
}

variable "broker_password" {
  type      = string
  sensitive = true
  default   = null
}
