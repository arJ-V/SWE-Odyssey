Yesterday t-cobalt imported its history: about 5,000 events in a few minutes. For the next 40
minutes no other tenant got a single webhook.

Make sure this cannot happen again. While any one tenant has a large backlog, every other tenant,
the ones we sign up from now on included, keeps getting its share of webhooks as its plan, or its
contract, provides, and each tenant's own webhooks keep arriving in the order they became due. Our
documented rules still hold.

`relayctl verify` must pass, and the change ships with `relayctl deploy`.
