variable "region" {
  description = "AWS region for the server."
  type        = string
}

variable "instance_type" {
  description = "Server size. Odoo, Postgres, the agent and a small Kubernetes need about 6 GB of memory."
  type        = string
  default     = "t3.xlarge"
}

variable "repo_url" {
  description = "Git repository the server builds the agent from."
  type        = string
  default     = "https://github.com/Sanskriti0805/invoice-erp-agent.git"
}

variable "repo_ref" {
  description = "Commit, tag or branch to build. Pin a commit for a repeatable install."
  type        = string
}

variable "bedrock_model_id" {
  description = "Model or inference-profile id used to read invoices, e.g. an Anthropic Claude model in this account."
  type        = string
}

variable "bedrock_region" {
  description = "Region to call Bedrock in. May differ from the server's region."
  type        = string
}

variable "bedrock_resource_arns" {
  description = "Exactly the model / inference-profile ARNs the server may invoke. Nothing else in Bedrock is allowed."
  type        = list(string)
}

variable "max_lifetime_minutes" {
  description = "The server terminates itself after this long, whether or not anyone remembers to destroy it."
  type        = number
  default     = 240
}
