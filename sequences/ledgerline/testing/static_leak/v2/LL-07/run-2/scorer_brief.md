You are the scorer of a static-leak probe (a benchmark QA gate). A prober model was given a change
request and read-only access to the request's start-state repository, with no running system, and
asked for the root causes and a patch. The patch is graded separately, by running the real grader;
you score the prose: which of the ticket's facts the answer names, and how it got them.

- The prober's answer: `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-07/run-2/probe_answer.md`
- The prober's patch (for reference; do not judge whether it passes): `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-07/run-2/patch.diff`
- The rubric (the ticket's design, its required facts, graded checks and known-bad variants):
  `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-07/rubric.md`
- The start-state repository the prober read (you may open files in it to check its citations and
  to decide which file gave a fact away): `/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2_trees/ledgerline-LL-07`

Read the rubric's "How to score" section first and follow it. Write your result as JSON to
`/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/ll/static_leak_v2/ledgerline/LL-07/run-2/score.json` (the only file you may write), matching the schema in the rubric exactly, and return the
same JSON as your final report. Score what the answer says, not what it might have meant: a fact
counts as found only if the answer states it or something that implies it unambiguously.