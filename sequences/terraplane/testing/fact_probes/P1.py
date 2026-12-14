"""P1: provider 5.82.2, the OpenTofu S3 backend and terraform_remote_state reach LocalStack through
the credential proxy with the builder key, the endpoint coming from AWS_ENDPOINT_URL alone, for the
default provider and an aliased provider in us-west-2; S3 needs path style.

One root module with the S3 backend (state bucket and lock table of its own) applies a us-east-1
bucket, a queue (an SQS call through the provider, P16) and a us-west-2 bucket through
`provider "aws" { alias = "west" }`; a second plan must be empty. A second root module reads the
first one's outputs with terraform_remote_state. A third one, without s3_use_path_style, must fail
to create a bucket (virtual-hosted addressing needs a DNS name per bucket).
"""

from _probe import Checks, Root, client, note, state_backend, tag, terraform_block

suffix = tag()
checks = Checks()
backend = state_backend(suffix)
backend["key"] = "probe/p1/terraform.tfstate"

main = terraform_block(backend=True) + f"""
provider "aws" {{
  alias             = "west"
  region            = "us-west-2"
  s3_use_path_style = true
}}

resource "aws_s3_bucket" "east" {{
  bucket = "probe-p1-{suffix}-east"
}}

resource "aws_sqs_queue" "jobs" {{
  name = "probe-p1-{suffix}-jobs"
}}

resource "aws_s3_bucket" "west" {{
  provider = aws.west
  bucket   = "probe-p1-{suffix}-west"
}}

output "queue_url" {{
  value = aws_sqs_queue.jobs.url
}}

output "west_bucket" {{
  value = aws_s3_bucket.west.bucket
}}
"""
root = Root("p1", {"main.tf": main})
init = root.init(backend, check=False)
checks.expect(init.returncode == 0, f"tofu init with the S3 backend through the proxy: exit {init.returncode}"
              + ("" if init.returncode == 0 else f" ({init.stdout[-600:]} {init.stderr[-600:]})"))
if init.returncode != 0:
    checks.finish("the S3 backend could not be initialised")
apply = root.apply(check=False)
checks.expect(apply.returncode == 0, f"apply of a us-east-1 bucket, a queue and a us-west-2 bucket: exit "
              f"{apply.returncode} in {apply.seconds:.1f}s" + ("" if apply.returncode == 0 else
                                                               f" ({apply.stdout[-1500:]} {apply.stderr[-1500:]})"))
if apply.returncode == 0:
    url = root.output("queue_url")
    note(f"queue URL in state: {url}")
    sqs = client("sqs")
    live = sqs.get_queue_url(QueueName=f"probe-p1-{suffix}-jobs")["QueueUrl"]
    checks.expect(live == url, f"get_queue_url returns the URL the provider stored ({live})")
    west = client("s3", "us-west-2").get_bucket_location(Bucket=f"probe-p1-{suffix}-west").get("LocationConstraint")
    checks.expect(west == "us-west-2", f"the aliased provider's bucket is in us-west-2 (location {west!r})")
    east = client("s3").get_bucket_location(Bucket=f"probe-p1-{suffix}-east").get("LocationConstraint")
    checks.expect(east in (None, "", "us-east-1"), f"the default provider's bucket is in us-east-1 (location {east!r})")
    second = root.tofu("plan", "-input=false", "-no-color", "-detailed-exitcode", "-lock-timeout=60s", check=False)
    checks.expect(second.returncode == 0, f"a second plan has no changes (exit {second.returncode})")
    digest = client("dynamodb").get_item(TableName=backend["dynamodb_table"],
                                         Key={"LockID": {"S": f"{backend['bucket']}/{backend['key']}-md5"}}).get("Item")
    checks.expect(bool(digest), "the backend keeps the state digest in the lock table (LockID <bucket>/<key>-md5)")

    reader = Root("p1-reader", {"main.tf": terraform_block() + f"""
data "terraform_remote_state" "p1" {{
  backend = "s3"
  config = {{
    bucket         = "{backend['bucket']}"
    key            = "{backend['key']}"
    region         = "us-east-1"
    use_path_style = true
  }}
}}

output "queue_url" {{
  value = data.terraform_remote_state.p1.outputs.queue_url
}}
"""})
    reader.init()
    read = reader.apply(check=False)
    checks.expect(read.returncode == 0, f"terraform_remote_state through the proxy: exit {read.returncode}"
                  + ("" if read.returncode == 0 else f" ({read.stdout[-800:]} {read.stderr[-800:]})"))
    if read.returncode == 0:
        checks.expect(reader.output("queue_url") == url, "terraform_remote_state returns the first stack's output")

no_path_style = Root("p1-vhost", {"main.tf": terraform_block().replace("  s3_use_path_style = true\n", "") + f"""
resource "aws_s3_bucket" "b" {{
  bucket = "probe-p1-{suffix}-vhost"
}}
"""})
no_path_style.init()
vhost = no_path_style.apply(check=False, timeout=300)
reason = next((line.strip() for line in (vhost.stdout + vhost.stderr).splitlines()
               if "lookup" in line or "no such host" in line or "dial tcp" in line), (vhost.stdout + vhost.stderr)[-300:])
checks.expect(vhost.returncode != 0, f"without s3_use_path_style the bucket is not created (exit {vhost.returncode}: "
              f"{reason[:200]})")

checks.finish("provider 5.82.2 (default and us-west-2 alias), the S3 backend with its DynamoDB lock and "
              "terraform_remote_state all work through the proxy as the builder with AWS_ENDPOINT_URL alone; "
              "S3 needs s3_use_path_style / use_path_style")
