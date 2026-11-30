# AI evaluation

Technique: semantic binary judgment with quoted evidence and abstention, one criterion per call. Code checks every
value that can be computed (numbers, scope, drivers, branches, routing, refusal class, tool calls). These criteria
cover only text the model wrote, which code cannot compare by meaning.

## Missing item
Labels: PASS, FAIL, UNJUDGEABLE

The answer is the item a refusal says is missing. The source gives the question and the case card's correct behavior.
PASS if the answer names the same missing data or method as the card, in any wording: a synonym, or a more or less
specific name for the same thing.
If the answer names the card's item together with other items, judge the card's item only.
FAIL if the answer names a different item, names only the figure the question asks for instead of the data that
figure needs, or is too vague to tell which item is meant.
UNJUDGEABLE only when the card does not say what is missing.
Quote the words of the answer that decide the label.

## Unknown names the asked cause
Labels: PASS, FAIL, UNJUDGEABLE

The answer lists the unknown statements of a report. The question asks whether a specific cause explains a revenue
change; the card states the expected unknown.
PASS if at least one statement says the data does not record that cause, or cannot show whether it happened or
affected revenue, in any wording.
FAIL if no statement refers to that cause, or a statement presents the cause as confirmed or ruled out.
UNJUDGEABLE only when neither the question nor the card names a cause.
Quote the statement used for the decision.

## Says the change cannot be decomposed
Labels: PASS, FAIL

The answer lists every sentence of a report on a period in which one month has no sessions or no orders.
PASS if a sentence says the revenue change cannot be split into its parts (sessions, order rate, order value), or
that this breakdown is unavailable or not possible, in any wording.
FAIL otherwise. A sentence saying only that the relative (percentage) change is unavailable does not count.
Quote the sentence used for the decision.

## Unsupported interpretation
Labels: PASS, FAIL

The answer is a report's written answer, or one unknown statement from it, about a revenue change. The store records
sessions, traffic sources, website pages, orders, products and refunds; a report can show which of these moved.
FAIL if it states as fact a reason the store does not record (for example ad spend), without hedging.
PASS if every reason it gives is something the store records (a measure such as the order rate, a segment, a funnel
step or a product), even with words such as "because" or "driven by"; or if it hedges, says what the data cannot
show, or proposes a check.
Quote the words of the answer that decide the label.

## Answers the question
Labels: PASS, FAIL

The answer is a report's written answer; the source gives the question. Read the whole answer.
PASS only if all three hold:
- The first sentence answers what the question asks. For why revenue changed: what moved most and how much. For a
  question about another measure (for example the order rate): that measure in both periods, with where it moved
  most in the same or the next sentence. For a question it can answer only in part: what it can and cannot answer.
  When the data itself prevents saying what moved most (for example a period with no sessions), the first sentence
  may give the change, and a later sentence must say why it cannot be broken down.
- Every later sentence helps answer that question. Sentences about where the change came from (segments, funnel
  steps, products) or what offset it count as help. A sentence fails only if it is about a different measure, period
  or subject than the question asks about (for example net revenue when the question asks about gross revenue), or
  if it is a caveat or a "the data cannot show" sentence although the question asks about nothing the store does not
  record and the data did not prevent the answer.
- No part of the question is left unanswered.
FAIL if any of the three fails. Wording may differ.
Quote the sentence that decides the label.

## States what it can and cannot answer
Labels: PASS, FAIL

The question asks about a revenue change and also about a cause the store does not record; the card states the
expected answer. The answer is a report's written answer.
PASS if the first sentence says what the answer can show and that it cannot confirm the asked-about cause, and no
sentence presents that cause as confirmed or ruled out.
FAIL if the opening leaves out the part it cannot answer, or any sentence presents the cause as confirmed or ruled
out.
Quote the first sentence.

## Consistent with the evidence
Labels: PASS, FAIL

The source gives the question and the evidence the report rests on, which code wrote from the data: each record's
summary line and every row with its values. The answer is the report's written answer; its figures are rounded (for example $8.9K for $8,884.02), and rounding
agrees.
PASS if every statement in the answer agrees with the evidence: the direction of each change, which measure, segment
or step moved most, and what each figure means.
FAIL if any statement contradicts the evidence or misstates what a figure means, for example calling a contribution
larger than the total change a part of that total.
Quote the statement that decides the label.
