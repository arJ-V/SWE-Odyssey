# Topic, v1. The caller names the topic. Every apply stamps the time into the last_applied tag, which
# the old ops dashboard showed beside each topic.

resource "aws_sns_topic" "topic" {
  name         = var.name
  display_name = var.display_name
  tags         = merge(var.tags, { last_applied = timestamp() })
}
