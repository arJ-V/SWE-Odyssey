Partners keep telling us that right after they create an order or add a line, the order is missing
from their order list for a second or so. The platform team says the replica runs about a second
behind the primary by design and will stay that way.

A client must always see its own writes: for 2 seconds after any request made with an API key changes
something, every read request made with that key reflects it, whatever it reads. All other reads,
single records as well as lists, should come from the replica, to take load off the primary; today
only lists do. Everything the API does today keeps working.

`shiftctl verify` must pass.
