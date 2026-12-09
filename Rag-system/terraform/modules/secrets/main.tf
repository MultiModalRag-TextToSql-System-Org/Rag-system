resource "aws_secretsmanager_secret" "openai_api_key" {
  name                    = "${var.name_prefix}/app/openai-api-key"
  description             = "OpenAI API key"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "cohere_api_key" {
  name                    = "${var.name_prefix}/app/cohere-api-key"
  description             = "Cohere API key"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "jwt_secret" {
  name                    = "${var.name_prefix}/app/jwt-secret"
  description             = "Application JWT signing secret"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "fernet_key" {
  name                    = "${var.name_prefix}/app/fernet-key"
  description             = "Fernet encryption key for saved database connections"
  recovery_window_in_days = 7
}
