# The events queue moved into the queue module without being recreated.
description = "dev orders: events queue moved into the queue module"

operation "state_mv" {
  stack = "dev/orders"
  from  = "aws_sqs_queue.events"
  to    = "module.events.aws_sqs_queue.this"
}
