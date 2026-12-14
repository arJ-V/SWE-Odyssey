output "outputs" {
  description = "The other stack's root outputs."
  value       = data.terraform_remote_state.this.outputs
}
