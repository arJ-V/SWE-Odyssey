# Board archive queue

The board team also needs an archive. Extend the `toy_board` component so that it creates a
second SQS queue, `toy-board-archive`, tagged `kind` = `archive`. The `toy-board` queue keeps its
`owner` = `board-team` tag. Ship it with `python3 deploy/deploy.py --component toy_board`.
