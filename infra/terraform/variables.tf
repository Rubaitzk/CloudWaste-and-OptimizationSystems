variable "region" {
  type    = string
  default = "us-east-1"
}
variable "name" {
  type    = string
  default = "cloudwaste"
}
variable "image_tag" {
  type    = string
  default = "latest"
}
variable "acm_certificate_arn" {
  type        = string
  description = "TLS certificate for the load balancer"
}
variable "alert_email" {
  type        = string
  description = "Receives budget and alarm messages"
}
variable "smtp_host" {
  type    = string
  default = "email-smtp.us-east-1.amazonaws.com"
}
variable "smtp_user" {
  type        = string
  sensitive   = true
  description = "Amazon SES SMTP user name"
}
variable "smtp_password" {
  type        = string
  sensitive   = true
  description = "Amazon SES SMTP password"
}
variable "monthly_budget_usd" {
  type    = number
  default = 300
}
