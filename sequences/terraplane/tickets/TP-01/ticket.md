# Stand up the reports service

Analytics is launching **reports**, which renders scheduled reports for our customers. It needs its
infrastructure in **dev and prod**, owned by **team-analytics**, tier 2. In each environment (`<env>` is
`dev` or `prod`):

- an output bucket `tp-<env>-reports-output-<account id>` for the rendered files; a report that is
  overwritten keeps its previous versions;
- a job queue `tp-<env>-reports-jobs`; a message received 5 times without being deleted moves to its
  dead-letter queue `tp-<env>-reports-jobs-dlq`;
- a runs table `tp-<env>-reports-runs`, keyed by `report_id` (a string) and `run_at` (a number);
- a role `tp-<env>-reports-renderer` that Lambda can assume. It may receive and delete messages on the job
  queue and read the queue's attributes, get and put objects in the output bucket, and get, put, update and
  query items in the runs table. Nothing else.

Set reports up the way our documented rules say a service is set up. What is deployed must be exactly what
the repository describes, and nothing that belongs to another service changes. Ship it with the normal
deploy (`python3 deploy/deploy.py`); `bin/planectl verify --all` must pass.
