# Assistant plan v2.1: a constitution, and a fine-tune on my writing

*v1 drafted 2026-09-13, the evening the depth-24 run succeeded. v2 on
2026-09-14 after reading the SFT code and the corpus properly. v2.1 on
2026-11-09: Echo becomes "she" and gets a character. Nothing here
has been built or run yet. `RUNDAY.md` stays the record of the training run.
Step-by-step guides for Opus live in `guides/`.*

## Goal

Turn the d24 chat model into a small assistant that behaves according to a
one-page constitution I write, and that has some of my voice. Keep
`joeflynn99/nanochat-d24` untouched so there is a clean before and after.

## What changed in v2

| v1 said | v2 says | Why |
|---|---|---|
| One combined SFT run from the **base** checkpoint | A short **second-stage SFT from the chat checkpoint** (`chatsft_checkpoints/d24/model_000466.pt`), with a replay slice of the original mix | Cheaper (~$3 a run on one H100, so 2–3 mix variants are affordable), and the only difference between before and after is our data. Base-start re-teaches chat from scratch and needs the full 800k-row mix every time |
| Voice comes from the raw personal corpus | Voice comes **two ways**: the scrubbed corpus, and the teacher rewriting constitution answers in my style from a written style guide plus few-shot samples of my prose | 243 documents behind two prompt templates teaches "when asked for a blog post, sound like Joe". It does nothing for ordinary answers. Style transfer by the teacher does |
| Corpus is ready | Corpus needs a **scrub pass** first | 3 rows contain Claude-written `[JOE: ...]` scaffolds from `01-Blog/Drafts` and `Ideas`; 15 documents are over ~2,000 tokens and `render_conversation` silently truncates at 2,048 (`nanochat/nanochat/tokenizer.py:222`) |
| Pass bar: no eval drops more than ~2 points | Same, plus a **blind pairwise judgement** on held-out prompts: I judge voice, the teacher judges constitution adherence | Benchmarks cannot see the thing we are changing |
| Teacher TBD | **Qwen3-8B** (Apache 2.0 per its model card, re-check on the day), served with vLLM on the pod | Fits one H100 in bf16 with our model alongside. vLLM turns hours of `generate()` into minutes |
| — | Optimizer shards are **not on HF** (`push_to_hf.py` skips them) | Every run needs `--load-optimizer 0`. The resulting "WARNING: optimizer checkpoint not found" is the one allowed WARNING line |
| Two references (Anthropic's constitution, HH-RLHF card) | Three: add **Microsoft's Humanist AI Code of Conduct** (draft, 2026-09-14) | Different shape (mission → absolute constraints → human control → defaults, with a "backstory" section). Read it for structure; its licence is not stated, so borrow ideas, not text |

## Added in v2.1 (2026-11-09)

Decided by Joe:

- **Echo is "she".** Backstory, constitution, and both posts use she/her
- **She gets a character, not just manners.** Deadpan, self-deprecating
  about costing $69, favourite colour blue, book taste borrowed from Joe's
  reviews, never flatters (Echo refuses to be Narcissus's mirror), does not
  repeat a claim just because she heard it. See principles P11–P15 in
  `constitution/CONSTITUTION.md`
- **The constitution is FINAL (Joe, 2026-11-12).** Approved as drafted, in
  `constitution/CONSTITUTION.md`. `CONSTITUTION_DRAFT.md` no longer exists.
  This closes item 1 of "Still to decide"

- **Headline question for post 2 (confirmed by Joe, 2026-11-09): can a $69
  model learn to know what she does not know?** Measure with a 2x2 on held-out prompts: answerable vs
  unanswerable questions, against answered vs "I don't know". A good result
  puts "I don't know" on the unanswerable ones only. The likely failure is
  hedging on everything (≈60% confidence), which is still a finding. Needs
  the paired test set described in `guides/01_constitution.md`, step 4

- **More sass (Joe, 2026-11-12).** "It's OK if some are gently offended
  from time to time." P13 is now "Sass is allowed. Cruelty is not": she
  teases the question and herself, never who someone is, and drops it when
  someone is upset. The judge rubric needs a question for each half
- **Voice setting: FULL (Joe, 2026-11-12).** Closes item 2 of "Still to
  decide". Every answer is in Joe's voice, not only the writing tasks. The
  data mix table below was written for *medium* (2,000 neutral rows, 1,500
  voiced) and needs revisiting before phase 3. Recommendation: flip it to
  about 3,000 voiced and 500 neutral, and keep the neutral set on disk so a
  medium variant costs only another ~$3 SFT run. Risk: full voice is the
  setting most likely to cost benchmark points and to leak sass into
  serious answers (≈50% confidence one of the two shows up)
- **Feelings and stories are allowed (Joe, 2026-11-12).** She has feelings
  and says so. Her stories come from her real history (two failed runs, the
  bill, the blue loop, Joe's reviews) or are plainly made up on request.
  She does not invent a human past, which would break absolute constraints
  3 and 5. Where that line sits is Claude's reading of Joe's request, and
  the wording in `CONSTITUTION.md` is waiting for his read
- **Phases 1 and 2 built (2026-11-15).** Corpus scrubbed to 212 rows and
  about 122,500 tokens (the wiki notes were LLM-written and 16 documents
  were duplicates; see `guides/02_corpus_scrub.md`). The four scripts are
  written and dry-run; the one gap is the optimiser step, which this laptop
  cannot run (see `guides/03_code.md`, section E). Guides 04 and 05 each
  open with an "As built" section that overrides their older steps
- **Echo's "before" gallery is saved (2026-11-15).** 20 prompts from
  joeflynnpm.com issue 68, in `results/gallery-before/`. The SFT pod
  answers the same prompts with the same settings for the "after" set
- **Maths is out of the next run (Joe, 2026-11-12)**, to keep it simple and
  the before and after clean. The GSM8K replay rows in the data mix stay:
  they are anti-forgetting, not a maths push. If maths comes back later it
  is a separate variant (~$3). Options then: (a) one-step sums with the
  calculator, on problems generated by a script; (b) nanochat's
  `chat_rl.py` on GSM8K, expect 1.7% to rise to roughly 5–8% (≈60%
  confidence, from memory of Karpathy's published numbers, not checked)
- **Script-generated sums are allowed (Joe, 2026-11-12).** Claude may write
  a generator script whose output is arithmetic training rows. This is the
  one exception to the no-Claude-data rule; prose conversations, critiques,
  and revisions still come from the teacher only
- **Book taste vs "no invented specifics".** Her opinions come from Joe's
  ~170 reviews, but she will misremember plots. P14 handles it: opinions are
  hers to give, plots and quotes are facts and fall under P2

## Honest expectations

- ~730M parameters, GPT-2 grade: CORE 0.2672, MMLU 37.7%, GSM8K 1.7%. A
  constitution shapes **behaviour**: tone, length, honesty about uncertainty,
  what it declines, what it says about itself. It cannot add knowledge or
  reasoning. Target: a polite, shorter, more honest small model with a
  recognisable voice. Not a mini Claude
- Forgetting is the main failure mode. Nice manners and a 10-point ARC-Easy
  drop is a failed run
- The before-and-after is the write-up, whichever way it goes

## Decisions already made

| Decision | Choice | Why |
|---|---|---|
| Method | Constitutional AI, **supervised stage only**: draft → critique → revise → SFT on revisions | nanochat has no preference training (`chat_rl.py` is REINFORCE on GSM8K). Add a preference stage only if this works |
| Teacher | Open-weight, permissive licence, run on the rented GPU | Our model is too weak to critique itself |
| Not Claude via the API for data | Ruled out | Anthropic Commercial Terms §D.4: no using the Services "to train competing AI models". Claude Code may write **code and edit documents** for this project. It must not author training conversations, critiques, or revisions. (Conservative reading; ASK JOE if a case is borderline) |
| Not HH-RLHF for SFT | Ruled out | Its own card warns against training dialogue agents on it |
| Constitution length | One page, 10–15 principles, each with a good and bad example | The constitution is not read at chat time; it drives data generation and evaluation |
| Constitution source | Written by me, borrowing structure freely | Anthropic's is CC0. Microsoft's licence is unstated |
| Starting checkpoint | Chat checkpoint (`model_000466.pt`), new tag `d24-joe` | See "What changed" |
| Output | New private HF repo `joeflynn99/nanochat-d24-joe` | Never overwrite `nanochat-d24` |
| Data home | Private HF **dataset** repo `joeflynn99/nanochat-d24-joe-data` | Contains my writing; never GitHub |

## Still to decide (ASK JOE)

Opus will raise these at the right moment. They are also listed in each guide.

1. ~~**The constitution itself.**~~ DONE 2026-11-12:
   `constitution/CONSTITUTION.md` is final and approved by Joe
2. **How much voice.** Three settings: *light* (voice only when asked to
   write), *medium* (short answers in my register, factual answers neutral),
   *full* (everything in my voice). Recommendation: medium, and generate
   *full* data anyway so the mix can be changed without another data pod
3. **Where the teacher runs.** On the pod (default, keeps my writing on
   hardware I rent) or via an API that serves open-weight models (cheaper,
   simpler, but my few-shot prose goes to another third party)
4. **Which mix variants to train** if the first run passes the eval bar
5. **Backstory.** The name is decided: **Echo** (2026-09-14), after the Greek
   nymph, because the model's answers kept repeating. Still Joe's
   call: the rest of what it says about itself, who trained it, what it cost,
   what it is bad at. A good bit for the post. Note: Fulcrum released a
   writing model also called Echo on 2026-09-10 (see "Prior art" below).
   The name stands unless Joe changes it; the clash is worth a line in post 2
6. **Whether to adopt any of Fulcrum's techniques** (see "Prior art" below)

## Prior art: Fulcrum's Echo (added 2026-10-04)

Fulcrum's Echo (echo.fulcrum.inc, 2026-09-10) is an open model post-trained
on Kimi K3 to write in a named author's voice, for under $5K. Three of its
ideas map onto this plan. All three are candidates, not decisions (ASK JOE).
Wiki summary: `03-Wiki/ai-engineering/echo-writing-model.md` in the vault.

| Idea | What Fulcrum did | How it could fit here |
|---|---|---|
| **Synthetic briefs** | A frontier model writes an outline/brief of each human post; SFT on *brief → original post*. Moved voice far more than SFT on raw posts | For the ~250–350 personal-corpus rows: the **teacher** (Qwen3-8B, on the pod) writes a short brief per chunk, and the row becomes brief → Joe's original text. Teacher-written, so it does not break the no-Claude-data rule. Adds a small step to phase 3 |
| **Elicitation** | Treat training as surfacing what the base model already knows, so little data is needed. Training on author B lifted author A's voice almost as much | Supports small, on-policy data over volume. **Caveat:** Fulcrum's base is a frontier-scale model that already knows many authors. A ~730M GPT-2-grade model knows far less, so expect a much smaller effect (≈70% confidence) |
| **Voice score** | Fine-tune an "expert" copy on one author; score text by mean per-token log p(expert) − log p(base). Strips out ordinary predictability. Used as the RL reward | Use as an **eval only** (no preference stage yet): fine-tune a throwaway expert copy of the chat checkpoint on the personal corpus, then score before/after answers to `test_prompts.jsonl`. Gives "did it learn the voice?" a number for post 2. Run on the pod alongside phase 4 |

Other notes from Fulcrum's write-up:

- **SFT on off-policy human text cost reasoning quality** in their runs, which
  is the same forgetting risk this plan already guards against with replay data
- **Echo beat the Pangram AI detector most of the time.** Useful context for
  the post if it discusses whether a small model can sound human

## Phases

Each phase has a guide in `guides/`. Summary:

| Phase | Where | Cost | Guide |
|---|---|---|---|
| 0. Constitution, style guide, held-out test prompts | Laptop | $0 | `guides/01_constitution.md` |
| 1. Corpus scrub | Laptop | $0 | `guides/02_corpus_scrub.md` |
| 2. Code: `assistant_sft.py`, `gen_constitution_data.py`, dry runs | Laptop | $0 | `guides/03_code.md` |
| 3. Generate data (drafts from our model, critiques and revisions from the teacher) | 1x H100, ~1.5 h | ~$5–6 | `guides/04_generate_data.md` |
| 4. Stage-2 SFT + evals, one variant | 1x H100, ~40 min | ~$3 | `guides/05_sft_and_eval.md` |
| 5. Extra variants (optional) | 1x H100 | ~$3 each | same |
| 6. Write-up (post 2) | Laptop | $0 | `WRITEUP2_OUTLINE.md` |

## Data mix (first variant)

| Source | Rows | Epochs | Purpose |
|---|---|---|---|
| Constitution revisions (teacher, neutral register) | ~2,000 | 2 | Behaviour |
| Constitution revisions rewritten in my voice | ~1,500 | 2 | Voice in ordinary answers |
| Personal corpus (scrubbed, chunked) | ~250–350 | 2 | Voice when writing |
| SmolTalk replay slice | ~10,000 | 1 | Anti-forgetting |
| MMLU aux-train replay | ~3,000 | 1 | Keeps the multiple-choice format |
| GSM8K train replay | ~1,000 | 1 | Keeps the calculator format |

Roughly 25k rows. Learning rate: `--init-lr-frac 0.2` or lower (the chat
checkpoint has already had one SFT at 0.8 with warmdown to zero). Opus should
treat these as starting values, and measure val bpb and ChatCORE every 100
steps so an over-cooked run is visible early.

## Budget

| Item | Estimate |
|---|---|
| Data generation, 1x H100 | ~$5–6 |
| SFT + eval, first variant | ~$3 |
| Two extra variants | ~$6 |
| Margin for one failed launch | ~$5 |
| **Total** | **~$20 of the ~$50 balance** (≈65% confidence) |

Measure on a small slice before committing to any full job. If drafts from
our model run slower than 20 prompts a minute on the H100, stop and rethink
(that is the step most likely to surprise).

## Rules carried over from run day

- One pod at a time, launched in `tmux new -d`, polled with short `tail`
- No script edits on the pod; fix locally, check, re-copy
- `uv sync --extra gpu --frozen` and `HF_HUB_ENABLE_HF_TRANSFER=0`
- Check for what must be **absent**, not just what must be present. Allowed
  WARNING lines: exactly one, `optimizer checkpoint not found`
- Upload before termination; verify termination in the console
- Re-read `corpus/MANIFEST.md` before any upload that includes the personal
  corpus. The employer-term filter is the only thing between the vault and a
  third party
- All HF repos private. Nothing containing my writing goes to GitHub

## Sources

- [Anthropic: Claude's new constitution (CC0)](https://anthropic.com/news/claude-new-constitution)
- [Claude's Constitution (PDF)](https://www-cdn.anthropic.com/d0636f72a9493d279ed36b33987da3430bcb5911/claudes-constitution_webPDF_26-02.02a.pdf)
- [Microsoft AI: Humanist AI Code of Conduct (draft, 2026-09-14)](https://microsoft.ai/code-of-conduct/)
- [Microsoft AI: announcement and consultation](https://microsoft.ai/news/mai-code-of-conduct/)
- [Anthropic Commercial Terms, §D.4](https://www.anthropic.com/legal/commercial-terms)
- [Anthropic/hh-rlhf dataset card](https://huggingface.co/datasets/Anthropic/hh-rlhf)
- [Qwen/Qwen3-8B model card](https://huggingface.co/Qwen/Qwen3-8B)
- [Bai et al., Constitutional AI (2022)](https://arxiv.org/abs/2212.08073)
- [Fulcrum: Introducing Echo, a writing model (2026-09-10)](https://echo.fulcrum.inc/)
