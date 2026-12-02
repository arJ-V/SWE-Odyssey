# Board queue

The board team needs a queue. Add a deploy component `toy_board` that creates the SQS queue
`toy-board` and tags it `owner` = `board-team`. Ship it with
`python3 deploy/deploy.py --component toy_board`.
