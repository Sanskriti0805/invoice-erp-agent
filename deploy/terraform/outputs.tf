output "instance_id" {
  value = aws_instance.agent.id
}

output "watch_setup" {
  description = "Follow the install on the server (no SSH, no open port)."
  value       = "aws ssm send-command --region ${var.region} --instance-ids ${aws_instance.agent.id} --document-name AWS-RunShellScript --parameters 'commands=[\"tail -n 30 /var/log/invoice-agent-setup.log\"]'"
}
