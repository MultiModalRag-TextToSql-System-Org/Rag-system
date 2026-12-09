resource "aws_mq_broker" "main" {
  broker_name = "${var.name_prefix}-rabbitmq"

  engine_type        = "RabbitMQ"
  engine_version     = var.engine_version
  host_instance_type = var.instance_type

  deployment_mode     = "SINGLE_INSTANCE"
  publicly_accessible = false

  subnet_ids = [var.private_app_subnet_ids[0]]

  security_groups = [
    var.rabbitmq_security_group_id
  ]

  auto_minor_version_upgrade = true

  logs {
    general = true
  }

  user {
    username = var.broker_username
    password = var.broker_password
  }
}
