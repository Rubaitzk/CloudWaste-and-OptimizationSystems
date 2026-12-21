resource "random_password" "db" {
  length  = 24
  special = false
}
resource "random_password" "app_db" {
  length  = 24
  special = false
}
resource "random_password" "admin_token" {
  length  = 40
  special = false
}
resource "random_password" "key_pepper" {
  length  = 48
  special = false
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

# primary with a synchronous standby in the second zone, daily backups and point-in-time recovery
resource "aws_db_instance" "primary" {
  identifier                = var.name
  engine                    = "postgres"
  engine_version            = "16"
  instance_class            = "db.m5.large"
  allocated_storage         = 100
  max_allocated_storage     = 1000
  storage_type              = "gp3"
  storage_encrypted         = true
  multi_az                  = true
  db_name                   = "cloudwaste"
  username                  = "cloudwaste"
  password                  = random_password.db.result
  db_subnet_group_name      = aws_db_subnet_group.main.name
  vpc_security_group_ids    = [aws_security_group.data.id]
  backup_retention_period   = 14
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.name}-final"
}

resource "aws_db_instance" "replica" {
  identifier             = "${var.name}-replica"
  replicate_source_db    = aws_db_instance.primary.identifier
  instance_class         = "db.m5.large"
  vpc_security_group_ids = [aws_security_group.data.id]
  skip_final_snapshot    = true
}

resource "aws_elasticache_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_cluster" "queue" {
  cluster_id         = "${var.name}-queue"
  engine             = "redis"
  node_type          = "cache.t4g.micro"
  num_cache_nodes    = 1
  subnet_group_name  = aws_elasticache_subnet_group.main.name
  security_group_ids = [aws_security_group.data.id]
}

resource "aws_s3_bucket" "data" {
  bucket_prefix = "${var.name}-"
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "archive-12-months"
    status = "Enabled"
    filter {
      prefix = "archive/"
    }
    expiration {
      days = 365
    }
  }
}

locals {
  secret_names = ["DATABASE_URL", "APP_DATABASE_URL", "READ_DATABASE_URL", "CW_APP_PASSWORD", "ADMIN_TOKEN", "KEY_PEPPER", "SMTP_USER", "SMTP_PASSWORD"]
  secrets = {
    DATABASE_URL      = "postgresql://cloudwaste:${random_password.db.result}@${aws_db_instance.primary.address}:5432/cloudwaste"
    APP_DATABASE_URL  = "postgresql://cw_app:${random_password.app_db.result}@${aws_db_instance.primary.address}:5432/cloudwaste"
    READ_DATABASE_URL = "postgresql://cw_app:${random_password.app_db.result}@${aws_db_instance.replica.address}:5432/cloudwaste"
    CW_APP_PASSWORD   = random_password.app_db.result # secret-scan-allow (reference, not a value)
    SMTP_USER         = var.smtp_user
    SMTP_PASSWORD     = var.smtp_password # secret-scan-allow (reference, not a value)
    ADMIN_TOKEN       = random_password.admin_token.result # secret-scan-allow (reference, not a value)
    KEY_PEPPER        = random_password.key_pepper.result
  }
}

resource "aws_secretsmanager_secret" "app" {
  for_each    = toset(local.secret_names)
  name_prefix = "${var.name}/${each.key}-"
}

resource "aws_secretsmanager_secret_version" "app" {
  for_each      = toset(local.secret_names)
  secret_id     = aws_secretsmanager_secret.app[each.key].id
  secret_string = local.secrets[each.key]
}
