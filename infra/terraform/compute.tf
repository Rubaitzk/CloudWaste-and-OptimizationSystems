# ECS on EC2: 2 to 10 m5.large nodes, service auto scaling and the scheduled actions of Assignment 2 Table 11
locals {
  services = {
    api       = { cpu = 512, memory = 512, min = 2, max = 6, port = 8000 }
    worker    = { cpu = 512, memory = 2048, min = 1, max = 10, port = 0 }
    dashboard = { cpu = 256, memory = 2048, min = 2, max = 30, port = 8501 }
    web       = { cpu = 256, memory = 128, min = 2, max = 4, port = 80 }
  }
  public = { for k, v in local.services : k => v if v.port > 0 }
  environment = {
    REDIS_URL   = "redis://${aws_elasticache_cluster.queue.cache_nodes[0].address}:6379/0"
    S3_ENDPOINT = "s3.${var.region}.amazonaws.com"
    S3_SECURE   = "1"
    S3_BUCKET   = aws_s3_bucket.data.id
    AWS_REGION  = var.region
    SMTP_HOST   = var.smtp_host
    SMTP_PORT   = "587"
  }
}

resource "aws_ecr_repository" "app" {
  for_each             = local.services
  name                 = "${var.name}-${each.key}"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = local.services
  name              = "/${var.name}/${each.key}"
  retention_in_days = 30
}

data "aws_iam_policy_document" "assume" {
  for_each = toset(["ecs-tasks.amazonaws.com", "ec2.amazonaws.com"])
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [each.key]
    }
  }
}

resource "aws_iam_role" "execution" {
  name_prefix        = "${var.name}-exec-"
  assume_role_policy = data.aws_iam_policy_document.assume["ecs-tasks.amazonaws.com"].json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "secrets" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = [for s in aws_secretsmanager_secret.app : s.arn] }]
  })
}

resource "aws_iam_role" "task" {
  name_prefix        = "${var.name}-task-"
  assume_role_policy = data.aws_iam_policy_document.assume["ecs-tasks.amazonaws.com"].json
}

resource "aws_iam_role_policy" "objects" {
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      Resource = [aws_s3_bucket.data.arn, "${aws_s3_bucket.data.arn}/*"]
    }]
  })
}

resource "aws_iam_role" "node" {
  name_prefix        = "${var.name}-node-"
  assume_role_policy = data.aws_iam_policy_document.assume["ec2.amazonaws.com"].json
}

resource "aws_iam_role_policy_attachment" "node" {
  role       = aws_iam_role.node.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role"
}

resource "aws_iam_instance_profile" "node" {
  name_prefix = "${var.name}-node-"
  role        = aws_iam_role.node.name
}

resource "aws_ecs_cluster" "main" {
  name = var.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

data "aws_ssm_parameter" "ecs_ami" {
  name = "/aws/service/ecs/optimized-ami/amazon-linux-2023/recommended/image_id"
}

resource "aws_launch_template" "node" {
  name_prefix   = "${var.name}-node-"
  image_id      = data.aws_ssm_parameter.ecs_ami.value
  instance_type = "m5.large"
  user_data     = base64encode("#!/bin/bash\necho ECS_CLUSTER=${aws_ecs_cluster.main.name} >> /etc/ecs/ecs.config\n")
  iam_instance_profile {
    arn = aws_iam_instance_profile.node.arn
  }
  network_interfaces {
    security_groups = [aws_security_group.app.id]
  }
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }
}

resource "aws_autoscaling_group" "nodes" {
  name_prefix             = "${var.name}-"
  min_size                = 2
  max_size                = 10
  desired_capacity        = 2
  vpc_zone_identifier     = aws_subnet.private[*].id
  default_instance_warmup = 180
  protect_from_scale_in   = true
  launch_template {
    id      = aws_launch_template.node.id
    version = "$Latest"
  }
  tag {
    key                 = "AmazonECSManaged"
    value               = "true"
    propagate_at_launch = true
  }
  lifecycle {
    ignore_changes = [desired_capacity]
  }
}

resource "aws_ecs_capacity_provider" "nodes" {
  name = "${var.name}-nodes"
  auto_scaling_group_provider {
    auto_scaling_group_arn         = aws_autoscaling_group.nodes.arn
    managed_termination_protection = "ENABLED"
    managed_scaling {
      status          = "ENABLED"
      target_capacity = 85 # fill a node to 85 % before adding another
    }
  }
}

resource "aws_ecs_cluster_capacity_providers" "main" {
  cluster_name       = aws_ecs_cluster.main.name
  capacity_providers = [aws_ecs_capacity_provider.nodes.name]
  default_capacity_provider_strategy {
    capacity_provider = aws_ecs_capacity_provider.nodes.name
    weight            = 1
  }
}

resource "aws_autoscaling_schedule" "morning" {
  scheduled_action_name  = "weekday-morning"
  autoscaling_group_name = aws_autoscaling_group.nodes.name
  recurrence             = "30 7 * * MON-FRI"
  min_size               = 3
  max_size               = 10
  desired_capacity       = 3
}

resource "aws_autoscaling_schedule" "evening" {
  scheduled_action_name  = "evening-and-weekend"
  autoscaling_group_name = aws_autoscaling_group.nodes.name
  recurrence             = "0 21 * * *"
  min_size               = 2
  max_size               = 10
  desired_capacity       = 2
}

resource "aws_ecs_task_definition" "app" {
  for_each           = local.services
  family             = "${var.name}-${each.key}"
  execution_role_arn = aws_iam_role.execution.arn
  task_role_arn      = aws_iam_role.task.arn
  network_mode       = "bridge"
  container_definitions = jsonencode([{
    name         = each.key
    image        = "${aws_ecr_repository.app[each.key].repository_url}:${var.image_tag}"
    cpu          = each.value.cpu
    memory       = each.value.memory
    essential    = true
    portMappings = each.value.port > 0 ? [{ containerPort = each.value.port, hostPort = 0 }] : []
    environment  = each.key == "web" ? [] : [for k, v in local.environment : { name = k, value = v }]
    secrets      = each.key == "web" ? [] : [for k, s in aws_secretsmanager_secret.app : { name = k, valueFrom = s.arn }]
    logConfiguration = {
      logDriver = "awslogs"
      options   = { "awslogs-group" = aws_cloudwatch_log_group.app[each.key].name, "awslogs-region" = var.region, "awslogs-stream-prefix" = each.key }
    }
  }])
}

resource "aws_lb" "main" {
  name               = var.name
  load_balancer_type = "application"
  subnets            = aws_subnet.public[*].id
  security_groups    = [aws_security_group.alb.id]
}

resource "aws_lb_target_group" "app" {
  for_each                      = local.public
  name                          = "${var.name}-${each.key}"
  port                          = each.value.port
  protocol                      = "HTTP"
  vpc_id                        = aws_vpc.main.id
  load_balancing_algorithm_type = "least_outstanding_requests"
  deregistration_delay          = 30
  health_check {
    path                = each.key == "api" ? "/health" : each.key == "dashboard" ? "/_stcore/health" : "/"
    interval            = 15
    unhealthy_threshold = 2
    healthy_threshold   = 2
  }
  dynamic "stickiness" {
    for_each = each.key == "dashboard" ? [1] : []
    content {
      type            = "lb_cookie"
      cookie_duration = 3600
    }
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app["web"].arn
  }
}

resource "aws_lb_listener_rule" "api" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app["api"].arn
  }
  condition {
    path_pattern {
      values = ["/v1/*", "/health", "/status", "/stats"]
    }
  }
}

resource "aws_lb_listener" "dashboard" {
  load_balancer_arn = aws_lb.main.arn
  port              = 8501
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app["dashboard"].arn
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

resource "aws_ecs_service" "app" {
  for_each        = local.services
  name            = each.key
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.app[each.key].arn
  desired_count   = each.value.min

  capacity_provider_strategy {
    capacity_provider = aws_ecs_capacity_provider.nodes.name
    weight            = 1
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  dynamic "load_balancer" {
    for_each = each.value.port > 0 ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.app[each.key].arn
      container_name   = each.key
      container_port   = each.value.port
    }
  }
  lifecycle {
    ignore_changes = [desired_count]
  }
  depends_on = [aws_lb_listener.https, aws_lb_listener.dashboard]
}

resource "aws_appautoscaling_target" "app" {
  for_each           = local.services
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.app[each.key].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = each.value.min
  max_capacity       = each.value.max
}

resource "aws_appautoscaling_policy" "target" {
  for_each = {
    api       = { metric = "ECSServiceAverageCPUUtilization", value = 60 }
    dashboard = { metric = "ECSServiceAverageMemoryUtilization", value = 65 }
  }
  name               = "${each.key}-target"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = "ecs"
  resource_id        = aws_appautoscaling_target.app[each.key].resource_id
  scalable_dimension = "ecs:service:DesiredCount"
  target_tracking_scaling_policy_configuration {
    target_value       = each.value.value
    scale_out_cooldown = 180
    scale_in_cooldown  = 900
    predefined_metric_specification {
      predefined_metric_type = each.value.metric
    }
  }
}

# workers start before the 01:00 nightly run
resource "aws_appautoscaling_scheduled_action" "nightly" {
  name               = "nightly-workers"
  service_namespace  = "ecs"
  resource_id        = aws_appautoscaling_target.app["worker"].resource_id
  scalable_dimension = "ecs:service:DesiredCount"
  schedule           = "cron(55 0 * * ? *)"
  scalable_target_action {
    min_capacity = 3
    max_capacity = 10
  }
}

resource "aws_appautoscaling_scheduled_action" "nightly_end" {
  name               = "nightly-workers-end"
  service_namespace  = "ecs"
  resource_id        = aws_appautoscaling_target.app["worker"].resource_id
  scalable_dimension = "ecs:service:DesiredCount"
  schedule           = "cron(30 2 * * ? *)"
  scalable_target_action {
    min_capacity = 1
    max_capacity = 10
  }
}

resource "aws_budgets_budget" "monthly" {
  name         = var.name
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}

output "load_balancer_address" {
  value = aws_lb.main.dns_name
}
