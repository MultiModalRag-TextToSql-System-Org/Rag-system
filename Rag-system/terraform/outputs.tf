output "aws_region" {
  value = var.aws_region
}

output "project_name" {
  value = local.name_prefix
}

output "vpc_id" {
  value = module.networking.vpc_id
}

output "alb_security_group_id" {
  value = module.security.alb_security_group_id
}

output "frontend_security_group_id" {
  value = module.security.frontend_security_group_id
}

output "backend_security_group_id" {
  value = module.security.backend_security_group_id
}

output "database_security_group_id" {
  value = module.security.database_security_group_id
}

output "redis_security_group_id" {
  value = module.security.redis_security_group_id
}

output "rabbitmq_security_group_id" {
  value = module.security.rabbitmq_security_group_id
}

output "alb_dns_name" {
  value = module.alb.alb_dns_name
}

output "alb_arn" {
  value = module.alb.alb_arn
}

output "frontend_target_group_arn" {
  value = module.alb.frontend_target_group_arn
}

output "backend_target_group_arn" {
  value = module.alb.backend_target_group_arn
}

output "ecs_cluster_name" {
  value = module.ecs.cluster_name
}

output "ecs_cluster_arn" {
  value = module.ecs.cluster_arn
}

output "ecs_execution_role_arn" {
  value = module.ecs.execution_role_arn
}

output "ecs_task_role_arn" {
  value = module.ecs.task_role_arn
}


output "ecs_backend_task_definition_arn" {
  value = module.ecs.backend_task_definition_arn
}

output "ecs_frontend_task_definition_arn" {
  value = module.ecs.frontend_task_definition_arn
}


output "ecr_backend_repository_url" {
  value = module.ecr.backend_repository_url
}

output "ecr_frontend_repository_url" {
  value = module.ecr.frontend_repository_url
}


output "s3_uploads_bucket_name" {
  value = module.s3.bucket_name
}

output "s3_uploads_bucket_arn" {
  value = module.s3.bucket_arn
}

output "s3_backend_policy_arn" {
  value = module.s3.backend_s3_policy_arn
}


output "rds_endpoint" {
  value = module.rds.db_endpoint
}

output "rds_port" {
  value = module.rds.db_port
}

output "rds_database_name" {
  value = module.rds.db_name
}

output "rds_secret_arn" {
  value = module.rds.db_secret_arn
}

output "rds_instance_identifier" {
  value = module.rds.db_instance_identifier
}


output "redis_endpoint" {
  value = var.enable_redis ? module.redis[0].primary_endpoint_address : null
}

output "redis_port" {
  value = var.enable_redis ? module.redis[0].port : null
}

output "redis_replication_group_id" {
  value = var.enable_redis ? module.redis[0].replication_group_id : null
}


output "rabbitmq_broker_arn" {
  value = var.enable_rabbitmq ? module.rabbitmq[0].broker_arn : null
}

output "rabbitmq_broker_endpoints" {
  value = var.enable_rabbitmq ? module.rabbitmq[0].broker_endpoints : null
}

output "openai_secret_arn" {
  value = module.secrets.openai_api_key_arn
}

output "cohere_secret_arn" {
  value = module.secrets.cohere_api_key_arn
}

output "jwt_secret_arn" {
  value = module.secrets.jwt_secret_arn
}

output "fernet_secret_arn" {
  value = module.secrets.fernet_key_arn
}

output "ecs_backend_service_name" {
  value = module.ecs.backend_service_name
}

output "ecs_frontend_service_name" {
  value = module.ecs.frontend_service_name
}
