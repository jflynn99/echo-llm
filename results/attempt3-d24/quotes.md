# Quotes from the d24 model (13 September 2026)

Pulled from `samples.md`, `logs/pretrain.log`, and `logs/main.log` for the
write-up. Verbatim, including the mistakes. nanochat's `chat_eval.py` scores
answers but does not save them, so there are no eval transcripts; the local
Q&A at the end was asked afterwards on the laptop.

## Chat model (after SFT, run-day samples)

**Confidently wrong about Shakespeare.** Town and year right; his father was a
glover, and there is no record of him attending any university.
> "Born in Stratford-upon-Avon, England, in 1564, Shakespeare was a son of
> wealthy merchant and was educated at the University of Oxford."

**Right answer, can't stop.**
> "The answer to this classic question is 4. This simple yet fundamental
> arithmetic operation is the foundation of arithmetic, and the number 2 is a
> natural starting point."

**Correct physics, then a bonus fact.**
> "The sky appears blue because the atmosphere scatters the shorter wavelengths
> of light, while the ground and buildings appear red due to the way they
> reflect and absorb light."

**On itself, generously.**
> "A language model is an artificial intelligence system that uses machine
> learning algorithms to understand and generate human language. [...] produce
> responses that are often indistinguishable from those of a human language
> expert."

**Poetry.**
> "The sea whispers secrets in my ear, / Of ancient tales and long-forgotten bones"

## Base model growing up (same prompts at three checkpoints)

| Prompt | Step 2,000 (CORE 0.19) | Step 4,000 (CORE 0.24) | Final, step 5,568 (CORE 0.27) |
|---|---|---|---|
| The capital of France is | the capital of the French Empire. It is the capital of the French Empire. | Paris, and the capital of France is Paris. The capital of France is Paris | Paris, which is located in the south of France. |
| My favorite color is | red. I love red. I love red. I love red. | blue. I'm not sure why, but I think it's because I'm | blue. I love the color blue. I love the color blue. |
| If 5*x + 3 = 13, then x is | 5. (it is 2) | 5*x + 3. | 5*x + 3. |
| If yesterday was Friday, then tomorrow will be | Saturday. (it is Sunday) | Saturday. | Saturday. |

France in three stages: an invented empire, the right answer on a loop, the
right answer with the wrong geography (Paris is in the north).

## Base model, unconditioned (no prompt at all, final checkpoint)

- "They say learning is the pearl of success. And you can learn from the saying!"
- "sunscreen is the icing on the eye round the world."
- "Mao executed Krishna Bhuta Maladar standard for training mantra."
- "...he couldn't un-see, they're going to take nouns, today was can you give me
  some good tips for me to impress and strom networking is not for them."
- "The Fanuc BItic® Family of instruments are designed to treat high grazing or
  hay quality, as well as hay with high bale density."

## Local Q&A on the laptop (CPU, chat model)

Asked 2026-09-13 via `scripts/chat_local.py -p`. Verbatim except the calculator
tool markup (`<|python_start|>16*7<|python_end|><|output_start|>112<|output_end|>`),
shown here as `[calc: 16*7 = 112]`.

**GSM8K's first test question** (correct answer: $18). It uses its calculator
perfectly, on a different problem it invented.
> **Q:** Janet's ducks lay 16 eggs per day. She eats three for breakfast every
> morning and bakes muffins for her friends every day with four. She sells the
> remainder at the farmers' market daily for $2 per fresh duck egg. How much in
> dollars does she make every day at the farmers' market?
>
> "First find the total number of eggs produced by the ducks per day: 16 eggs/day
> * 7 days/week = [calc: 16*7 = 112] 112 eggs/week
> Then multiply the number of eggs by the number of weeks in a month [...] 448 eggs/month
> Then multiply the number of eggs by the cost per egg [...] $896
> Then subtract the cost of the eggs from the total number of sales to find how
> much money she makes from the total revenue: $896 - $448 = $448
> #### 448"

**Capital of Australia.** Right city, then the wrong everything else.
> "The capital of Australia is Canberra. It is a bustling metropolis located in
> the southeastern part of the country [...] Canberra is situated on the coast
> and is home to a diverse range of attractions, including the Australian
> Museum, the Sydney Opera House, and the National Maritime Museum."

**Strawberry.** The whole answer.
> "The word "strawberry" has 4 letters: 2 'r's."

**Who are you?** (GSM8K score: 1.7%)
> "I'm an AI assistant specialized in mathematics and logic. I'm here to help you
> explore mathematical concepts, solve problems, and think through logical
> puzzles. [...] I don't just provide answers; I aim to guide you through the
> reasoning process [...] What's on your mind?"

**Renewable resource (ARC-style).** Correct: wind. Explains why oil and natural
gas are not renewable, never mentions coal.

**Python sum function.** Correct, clean, and offers a manual loop version too.
The most competent answer it gave.
