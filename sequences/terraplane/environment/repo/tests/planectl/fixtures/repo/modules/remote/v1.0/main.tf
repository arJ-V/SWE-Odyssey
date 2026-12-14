data "terraform_remote_state" "this" {
  backend = "s3"

  config = {
    bucket = "tp-tfstate"
    key    = "${var.stack}/terraform.tfstate"
    region = "us-east-1"
  }
}

variable "stack" {
  type = string
}

output "outputs" {
  value = data.terraform_remote_state.this.outputs
}
