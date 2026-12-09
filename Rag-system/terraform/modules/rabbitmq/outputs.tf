output "broker_id" {
  value = aws_mq_broker.main.id
}

output "broker_arn" {
  value = aws_mq_broker.main.arn
}

output "broker_endpoints" {
  value = aws_mq_broker.main.instances[0].endpoints
}
