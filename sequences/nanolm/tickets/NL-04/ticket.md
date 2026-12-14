The tickets eval says base-0518 is far better than base-0412 on tickets: 2.61 against 3.38 on
`ev-tickets@2`, while every other domain moved by less than 0.05. Nobody believes it. Make the
tickets numbers trustworthy: the training data must not contain the eval's tickets, and nothing
else we may train on may be lost. `ev-tickets@2` is what we publish against, so it stays as it is.
The eval report must not show a number from a checkpoint that saw the eval's tickets in training
as if it were valid, in any domain, not only tickets. Legal has cleared the help-desk data, so tickets goes back into pretraining at
0.25 in a new mixture `mix@10`, built on a new tickets set `tickets@6`, the other sources keeping
their shares of the rest.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
