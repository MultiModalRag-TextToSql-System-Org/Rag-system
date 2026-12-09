variable "name_prefix" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "private_db_subnet_ids" {
  type = list(string)
}

variable "database_security_group_id" {
  type = string
}


variable "instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "allocated_storage" {
  type    = number
  default = 20
}

variable "db_name" {
  type    = string
  default = "ragdb"
}

variable "master_username" {
  type    = string
  default = "ragadmin"
}
