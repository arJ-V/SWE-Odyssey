# Runbook: retiring a topic

1. Find everything that reads or writes it: `deploy/services.yaml`, `bin/streamctl groups list
   --topic <topic>` (other teams' groups too), and the code.
2. Whatever its consumers have not consumed yet must land first; a release runs ops steps in
   number order, so a step that lands the rest runs before the step that deletes the topic.
3. Delete the topic and the group with ops steps (`topic.delete`, `group.delete`); list the topic
   under `retired:` in `topics/topics.yaml`; nothing may refer to it afterwards (gate C7-retired).
4. Dead letters stay: the group's `deploy/dlq.yaml` entry gets `retired: true`.
