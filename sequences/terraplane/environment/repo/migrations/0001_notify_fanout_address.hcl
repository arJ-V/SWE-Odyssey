# The fan-out topic was a resource of the prod notify stack itself before the stack moved to the
# topic module; this moved its state to the module's address without recreating the topic.
description = "prod notify: fan-out topic moved into the topic module (PLAT-207)"

operation "state_mv" {
  stack = "prod/notify"
  from  = "aws_sns_topic.fanout"
  to    = "module.fanout.aws_sns_topic.topic"
}
