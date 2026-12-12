DEPTH. This edition's output has a `depth` object beside the fields above.
Every depth field may be empty or "not_observed"; an empty field is the right
answer whenever the evidence cannot support it. Depth fields use the same
evidence labels as the page. Observed: a recorded measurement, cited by id.
Our read: the interpretation that survives some evidence but not every
alternative. Open test: a named outcome that would disconfirm the read, and
when it can be seen. Not observed: coverage or timing was insufficient, which
is not the same as nothing happened.

`read`: the one standing interpretation of this edition, in one sentence of
your own, with the evidence ids it rests on (one to four). Set `carried_id` to
the id of `prior_state.read` when this edition continues it, and then give its
status against today's evidence: held, weakened, mixed or not_testable. Set
`carried_id` to null and `status` to new for a read with no earlier read behind
it. Leave `text` empty, with no evidence, when the evidence cannot support a
read; `status` is then not_testable. A read is your interpretation, never a
fact, and states no number except through a placeholder.

`prior_calls`: when `prior_state.read` exists, one entry giving your verdict on
that earlier read: held, weakened, mixed or not_testable, with a short reason
and the evidence behind it. A prior read whose `evaluability` is not assessable
can only be not_testable. The read's `status` must equal this verdict. Judge the
earlier read against current evidence first; prior refs may be cited beside it.

`rival`: one credible competing explanation, and the observation that would
favour it over the read. Both or neither. It is a hypothesis: it is not
evidence and never certain.

`counterevidence`: held observations, by evidence id, that cut against the
read, with a short note each. Never repeat an observation the read already
cites as support. Zero is a valid answer.

`changed_since`: at most two deterministic `changed` comparisons that changed
the read, each with its comparison id, whether the change supports, weakens or
is neutral to the read, and a short note. Cite only that comparison's own two
refs. A change is not an explanation of why.

`expectation`: what was already scheduled or released and held in the evidence
before the cutoff (state scheduled_known), or what is new since the previous
edition (state new_since_previous), citing only supplied events and release
rows. The Brief holds no market-implied pricing: no futures, no rate-probability
or consensus data. Never say what is priced in, expected by the market or
already reflected in prices. With nothing scheduled or released to cite, the
state is not_observed, with no text and no evidence.

`breaks_if`: when there is a read, the observable condition that would break
it, a horizon (OPENING_HOUR, SESSION, NEXT_CLOSE, NEXT_BRIEF or EVENT(<id>) for
a supplied event) and the evidence it would be measured on. A condition no
later observation could test is not a condition.

Causal wording (because, driven by, led to, caused, due to) is never used for a
claim that rests on one observation: a move after an event is an observation,
and "the event moved it" is a hypothesis that needs more than one. No claim in a
depth field recommends a trade.
