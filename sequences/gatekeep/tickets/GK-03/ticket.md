A security review found that, with an ordinary t-acme token,
`/t/t-acme/orders/..%2F..%2Ft-birch/orders/9` returned t-birch's order 9. Fix it. Our documented rules
still hold, and nothing legitimate that works today may stop working.
