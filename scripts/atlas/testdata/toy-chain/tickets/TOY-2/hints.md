`toy_board` already exists from the earlier ticket; a component's `deploy()` is run again on every
deploy, so it must leave the first queue's tags alone.
