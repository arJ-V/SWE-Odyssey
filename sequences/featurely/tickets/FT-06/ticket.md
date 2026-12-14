Since churn v4 went live (it was retrained on the new point-in-time training sets), its precision on
last week's cohort fell from 0.41 to 0.29. Growth re-checked the training sets against the catalog and
they are right, but for some customers and moments the scorer is not given what the training set holds
for that same customer and moment. Those training sets are the truth here: v4 was trained on them, so
the scorer has to be given what they hold, not the other way round. Our nightly parity check reported
nothing.

Fixed means: for every feature we serve, at any moment, the scorer and Risk's order service (which
reads the online store directly) get what a training set built for that moment holds; the streaming
features keep serving as they do; and the parity check flags this kind of difference from now on. It
has to work with our standard `bin/featctl deploy` (the tool belongs to the platform team). Our
documented rules still hold, and `bin/featctl validate` must pass.
