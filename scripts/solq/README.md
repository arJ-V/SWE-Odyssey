# Sol queue

Runs GPT-6.2 Sol paired screens **one agent at a time**, unattended, and saves every run to S3.

```
solq.py submit ──► SQS FIFO odyssey-sol.fifo (one message group: strictly in order)
                      │
                      ▼
   ECS Fargate service odyssey-solq/dispatcher (exactly 1 task; maxPercent 100 so never 2)
      1. waits until no run_paired.py is alive on any odyssey-build-* box
      2. preflight on the target box: repo, harbor, uv, docker, ≥30G disk, sequence compiles
      3. checks the OpenAI key (SSM /odyssey/openai-api-key) against gpt-6.2-sol
      4. ssh → box_paired.sh gpt62sol ... with ATLAS_HARBOR_SLOTS=1 (key on stdin, memory only)
      5. every 2 min: alive? cancel? key fault (401) → stop, wait for a new key, resume
      6. after the run: any trial with a 401 / turn.failed / non-timeout exception, or no
         result, is moved to jobs/solq-quarantine/ on the box and rerun (default 2 retries;
         key faults don't use a retry)
      7. jobs dir (minus compiled tasks) + quarantine → s3://odyssey-sol-results-543746797318/runs/<seq>/<id>/
         index/<finished>-<seq>-<id>.json holds the speedup line and outcome
```

State (`state/current.json`) and status (`status.json`) live in S3, so a restarted task resumes
the job in flight (box_paired.sh skips jobs that already have a result).

## Use (needs AWS credentials in the environment)

```
python3 scripts/solq/solq.py submit 7 gatekeep                       # box 7, ~/SWE-Odyssey, jobs/sol/gatekeep
python3 scripts/solq/solq.py submit 7 mediavault --repo ~/SWE-Odyssey-mv
python3 scripts/solq/solq.py submit 2 relaybox --jobs jobs/v2-screen --only exp
python3 scripts/solq/solq.py status | results | cancel <id> | pause | resume
<key> | python3 scripts/solq/solq.py key                               # rotate the OpenAI key
```

`submit` validates fields and runs the same preflight before queueing, so a broken sequence is
never queued; the dispatcher validates again and rejects (never crashes on) a bad message.

Logs: CloudWatch `/odyssey/solq`. Code: the task downloads `code/dispatcher.py` from the bucket at
start, so to deploy a change upload it there and run
`aws ecs update-service --cluster odyssey-solq --service dispatcher --force-new-deployment`
(safe mid-run: the new task resumes from `state/current.json`).

AWS pieces: SQS `odyssey-sol.fifo`; S3 `odyssey-sol-results-543746797318` (public access blocked);
SSM SecureStrings `/odyssey/openai-api-key`, `/odyssey/solq-ssh-key`; IAM roles
`odyssey-sol-dispatcher` (task; least privilege) and `odyssey-solq-exec`; SG
`sg-034110a693e4433f7` (allowed into the build boxes' SG on 22); log group `/odyssey/solq`.
The dispatcher's public key is `dispatcher_ssh.pub` (in each box's authorized_keys).
