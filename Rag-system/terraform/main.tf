module "networking" {
  source = "./modules/networking"

  project_name       = var.project_name
  vpc_cidr           = var.vpc_cidr
  availability_zones = local.availability_zones
  enable_nat_gateway = var.enable_nat_gateway
}

module "security" {
  source = "./modules/security"

  project_name = local.name_prefix
  vpc_id       = module.networking.vpc_id
}


module "alb" {
  source = "./modules/alb"

  name_prefix                = local.name_prefix
  vpc_id                     = module.networking.vpc_id
  public_subnet_ids          = module.networking.public_subnet_ids
  alb_security_group_id      = module.security.alb_security_group_id
  frontend_security_group_id = module.security.frontend_security_group_id
  backend_security_group_id  = module.security.backend_security_group_id
}


module "ecs" {
  source = "./modules/ecs"

  name_prefix                = local.name_prefix
  aws_region                 = var.aws_region
  backend_image_uri          = "${module.ecr.backend_repository_url}:demo-2026-12-07"
  frontend_image_uri         = "${module.ecr.frontend_repository_url}:demo-2026-12-07"
  ecs_subnet_ids             = module.networking.public_subnet_ids
  backend_security_group_id  = module.security.backend_security_group_id
  frontend_security_group_id = module.security.frontend_security_group_id
  backend_target_group_arn   = module.alb.backend_target_group_arn
  frontend_target_group_arn  = module.alb.frontend_target_group_arn

  openai_api_key_arn = module.secrets.openai_api_key_arn
  cohere_api_key_arn = module.secrets.cohere_api_key_arn
  jwt_secret_arn     = module.secrets.jwt_secret_arn
  fernet_key_arn     = module.secrets.fernet_key_arn

  db_secret_arn = module.rds.db_secret_arn
  db_endpoint   = module.rds.db_endpoint
  db_port       = module.rds.db_port
  db_name       = module.rds.db_name

  depends_on = [module.alb]
}


module "ecr" {
  source = "./modules/ecr"

  name_prefix = local.name_prefix
}


module "s3" {
  source = "./modules/s3"

  name_prefix    = local.name_prefix
  aws_region     = var.aws_region
  task_role_name = module.ecs.task_role_name
}


module "rds" {
  source = "./modules/rds"

  name_prefix                = local.name_prefix
  vpc_id                     = module.networking.vpc_id
  private_db_subnet_ids      = module.networking.private_db_subnet_ids
  database_security_group_id = module.security.database_security_group_id
}


module "redis" {
  count  = var.enable_redis ? 1 : 0
  source = "./modules/redis"

  name_prefix             = local.name_prefix
  private_app_subnet_ids  = module.networking.private_app_subnet_ids
  redis_security_group_id = module.security.redis_security_group_id
}


module "rabbitmq" {
  count  = var.enable_rabbitmq ? 1 : 0
  source = "./modules/rabbitmq"

  name_prefix                = local.name_prefix
  private_app_subnet_ids     = module.networking.private_app_subnet_ids
  rabbitmq_security_group_id = module.security.rabbitmq_security_group_id
  broker_username            = var.broker_username
  broker_password            = var.broker_password
}


module "secrets" {
  source = "./modules/secrets"

  name_prefix = local.name_prefix
}
