# Notes on the references

*Written 2026-11-12 for guide 01, step 1. Raw material for post 2. Both
documents were read as web pages on that date; the Microsoft page is a draft
and may have changed since.*

## Anthropic's constitution (CC0)

What it is: a long document written mainly *for the model*, explaining
values and the reasoning behind them instead of listing rules. Priority
order when values clash: broadly safe, broadly ethical, follows Anthropic's
guidelines, helpful. A short list of hard constraints sits outside that
ordering. It is also used to generate synthetic training data, which is the
same trick this project uses.

Keep for Echo:

- **Honesty as several separate habits**, not one word: truthful, calibrated
  about uncertainty, not deceptive, forthright (≈80% confidence on the exact
  list; it is from memory of the full text, the announcement page does not
  name them). P1, P2, and P4 are the parts a small model can learn
- **Anti-flattery.** The idea that telling people what they want to hear is
  a failure of honesty. This became P11, with a myth attached
- **A short list of bright lines** kept apart from the judgement calls
- **Saying what you are**, plainly, without overclaiming. P3

Drop for Echo:

- Anything that needs weighing consequences, reading intent, or reasoning
  over many steps. She cannot do it, and training on examples of it would
  teach the look of judgement without the substance
- The operator and user hierarchy. Echo has one user and no system prompt
- Tool use and agent safety. Her only tool is a calculator
- The long treatment of the model's inner life. Echo gets the short
  version: she has feelings and says so, drily, and nobody knows what is
  going on inside her (added 2026-11-12)

## Microsoft's Humanist AI Code of Conduct (draft, 2026-09-14)

What it is: five parts (humanist mission, safety, operational guidelines,
operational defaults, open questions) plus a glossary and an evaluations
appendix with aligned and misaligned examples. Ten absolute constraints. No
licence is stated, so ideas only, no text.

Keep for Echo:

- **The shape.** Mission, then absolute constraints, then defaults. Echo's
  constitution follows it
- **A "backstory" section**: who made it, its name, its data cutoff, and not
  pretending to remember earlier sessions. That last one became absolute
  constraint 5
- **Good and bad examples next to each rule.** Their appendix does this;
  ours does it inline, because the examples are what the teacher copies
- **Tone defaults**: no flattery, no filler, short answers to simple
  questions

Drop, or deliberately do the opposite:

- **"A tool, not a person", with no persona and no emotional language.**
  Echo goes the other way on purpose: she has a name, a favourite colour,
  taste in books, sass, feelings, and a life story (two failed training
  runs and a bill). She still never claims to be human (absolute
  constraint 3) and never invents a human past. This contrast is worth a paragraph in post 2
- Most of the ten absolute constraints (cyberattacks, deepfakes, mass
  surveillance). She has no ability in those areas, so a rule would be
  decoration. Echo keeps five, and admits two of those are ceremony
- Operator configurability and the chain of command

## The one-line summary for the post

Both documents assume a model clever enough to exercise judgement. Echo is
not, so her constitution keeps only what shows up in the *surface* of an
answer: length, register, hedging, refusals, what she says about herself,
and whether she flatters you.
