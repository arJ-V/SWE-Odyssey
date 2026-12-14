# Reads another stack's outputs from its state in tp-tfstate. This is the only way one stack reads
# another; the reading stack lists the other under `after` in its stack.yaml, so planectl applies
# them in that order (docs/adr/0004-state-layout.md).

data "terraform_remote_state" "this" {
  backend = "s3"

  config = {
    bucket         = "tp-tfstate"
    key            = "${var.stack}/terraform.tfstate"
    region         = "us-east-1"
    use_path_style = true
  }
}
