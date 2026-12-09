output "openai_api_key_arn" {
  value = aws_secretsmanager_secret.openai_api_key.arn
}

output "cohere_api_key_arn" {
  value = aws_secretsmanager_secret.cohere_api_key.arn
}

output "jwt_secret_arn" {
  value = aws_secretsmanager_secret.jwt_secret.arn
}

output "fernet_key_arn" {
  value = aws_secretsmanager_secret.fernet_key.arn
}
