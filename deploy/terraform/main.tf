# One server that installs the Helm chart on a single-node Kubernetes (k3s).
#
#   - no inbound ports at all: the only way in is AWS Systems Manager, through IAM
#   - the server may call exactly the Bedrock models listed in var.bedrock_resource_arns
#   - the disk is encrypted, instance metadata requires a session token
#   - it terminates itself after var.max_lifetime_minutes

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

resource "aws_security_group" "agent" {
  name_prefix = "invoice-agent-"
  description = "invoice-erp-agent: no inbound; outbound for image pulls, Systems Manager and Bedrock"
  vpc_id      = data.aws_vpc.default.id

  egress {
    description = "outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_iam_role" "agent" {
  name_prefix = "invoice-agent-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.agent.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "bedrock" {
  name = "invoke-listed-models-only"
  role = aws_iam_role.agent.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["bedrock:InvokeModel"]
      Resource = var.bedrock_resource_arns
    }]
  })
}

resource "aws_iam_instance_profile" "agent" {
  name_prefix = "invoice-agent-"
  role        = aws_iam_role.agent.name
}

resource "aws_instance" "agent" {
  ami                                  = data.aws_ssm_parameter.ubuntu.value
  instance_type                        = var.instance_type
  subnet_id                            = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids               = [aws_security_group.agent.id]
  iam_instance_profile                 = aws_iam_instance_profile.agent.name
  associate_public_ip_address          = true # outbound only; the security group has no inbound rule
  instance_initiated_shutdown_behavior = "terminate"
  user_data_replace_on_change          = true

  user_data = templatefile("${path.module}/cloud-init.sh.tftpl", {
    repo_url             = var.repo_url
    repo_ref             = var.repo_ref
    bedrock_model_id     = var.bedrock_model_id
    bedrock_region       = var.bedrock_region
    max_lifetime_minutes = var.max_lifetime_minutes
  })

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2 # pods reach the instance role through one extra hop
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 40
    encrypted   = true
  }

  tags = {
    Name = "invoice-erp-agent"
  }

  lifecycle {
    ignore_changes = [ami]
  }
}
