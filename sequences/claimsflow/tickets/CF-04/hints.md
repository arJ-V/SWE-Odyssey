# What a teammate would tell you first

- A payout is identified by `<claim_id>:<payout_seq>`. The rule here is: record that identity in
  `payouts` with a conditional write before calling the bank, pass it to the bank as the
  idempotency key, mark the row paid afterwards, and treat a repeat of a recorded identity as
  "continue or done", never as a new payout. Today the function calls the bank first and records
  afterwards, so an attempt that dies between the two is paid again on the next delivery.
- A queue hands a message out again when the visibility timeout has passed and the message was
  not deleted. A function that may run longer than the visibility timeout gets the same message
  again; here the next delivery starts after the first attempt has ended, not during it.
- A FIFO queue delivers a message group in order: a message that keeps failing blocks every later
  message of its group until a redrive policy moves it after `maxReceiveCount` receives. The
  dead-letter queue of a FIFO queue must itself be a FIFO queue. The deploy helper refuses a
  mixed pair and only logs it, which is why nothing is attached today; forcing a standard queue
  onto the FIFO queue makes receives fail on this platform.
- Sending a message to a FIFO queue with a deduplication id the queue has seen in the last five
  minutes is accepted and silently dropped. A redrive has to keep the body (the identity) and the
  message group, and use a new deduplication id.
- Only `common/payouts.py` may send to the payout queue; the gate checks it.
- The limit check and the paid total belong in the same DynamoDB transaction as the payout row;
  a cancelled transaction says which of its conditions failed.
- The bank answers after its latency whether or not it has seen the idempotency key; its normal
  latency is over a second.
