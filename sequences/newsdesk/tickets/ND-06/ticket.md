# Breaking-news emails are not sent

Readers who signed up for a section are supposed to get an email the moment an article tagged
`breaking` goes live in it. Support says nobody has received one in weeks. The hourly digests
still arrive. On-call adds that `newsletter-dlq` has been collecting messages on and off.

## What we need

- When an article whose tags include `breaking` goes live, every subscriber of its section gets
  **one** alert email, sent from `breaking@newsdesk.invalid`, within 30 seconds. The subject
  contains the headline (as today: `Breaking: <headline>`). This has to work whatever other tags
  the article carries.
- An article that is not tagged `breaking` sends no alert. It still appears in its section's next
  digest, like every other new article (breaking ones too); digests keep coming from
  `digest@newsdesk.invalid`.
- If the same publish event reaches the mailer again, nobody gets a second alert for it.
- A failed send is never silent. If SES does not accept an alert, the message is retried and,
  after three receives, lands on `newsletter-dlq` (`newsletter-queue`'s redrive policy says 3),
  within four minutes.
  Subscribers who already got the alert do not get it again on the retry. A message whose alerts
  all went out leaves nothing on the dead-letter queue.
- A fresh environment (`deploy.py --all`) comes up able to send alerts without anyone setting
  anything up by hand.

`bin/deskctl verify` passes (neither `gate/` nor `bin/deskctl` changes); the change is in the repository and deployed with
`deploy/deploy.py`, and the code running in the four functions is what the repository packages.
