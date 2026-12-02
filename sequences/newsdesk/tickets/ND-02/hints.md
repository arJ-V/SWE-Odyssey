# What you need to know for this one

- A route added to the API is not served by the `prod` stage until the API is released: the route
  registry carries a release number, and the stage only moves to the new route set when that
  number is raised. Until then the new route answers 403. The verify gate also wants the route
  registry and the content service's own route table to agree.
- A Step Functions wait on a timestamp only accepts UTC with a trailing `Z` on this platform. A
  time without a zone fails the execution, and so does a numeric offset such as `+09:00` or
  `+00:00`. A time that is already past lets the wait finish at once.
- A running execution's input cannot be changed, and an execution name can be used only once per
  state machine: starting another execution under a used name fails, even after the first was
  stopped.
- Consumers act on a publish event only if its revision is newer than the one they applied. A
  scheduled publication that goes out as an ordinary publish event at its time therefore behaves
  like any other publication, and nothing downstream needs to know about schedules.
- Messages that cross a component boundary have a contract, and the verify gate checks the shape
  of every contract.
- Shared library code is packaged into every function.
