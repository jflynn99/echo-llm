# Guide 02: scrub and chunk the personal corpus

Laptop only. No cost. Input: `corpus/personal_sft.jsonl` (243 rows, built
2026-07-26 by `scripts/prep_corpus.py`). Output: `corpus/personal_sft_v2.jsonl`
and an updated manifest. Both stay git-ignored.

## Why

Two verified problems (2026-09-14):

1. **Not all of it is Joe's writing.** The vault's `01-Blog/Drafts` and
   `01-Blog/Ideas` folders contain Claude-written scaffolds. 3 rows contain
   the literal string `[JOE:` and at least one starts with a
   `> [!info] Working notes` callout. Training on those teaches the model to
   write like Claude briefing Joe, which is the opposite of the goal
2. **Long documents are silently cut.** `render_conversation` truncates at
   2,048 tokens (`nanochat/nanochat/tokenizer.py:222`). 15 rows are over
   8,000 characters (~2,000+ tokens), the longest is 20,194 characters. The
   tail of every one of those is thrown away, and the truncated conversation
   ends without an `<|assistant_end|>` token

A third, smaller one: every row uses one of two prompt templates
("Write something in your own voice about: X" / "Write a blog post titled
'X'."). That is fine for the "voice when writing" slice, but do not expect it
to change ordinary answers. That is what the teacher rewrite in guide 04 is
for.

## Step 1: `scripts/scrub_corpus.py`

Reads `corpus/personal_sft.jsonl`, writes `corpus/personal_sft_v2.jsonl` and
`corpus/SCRUB_REPORT.md`. Rules, in order:

1. **Drop** any row whose assistant text contains `[JOE:`, `> [!info]`,
   `> [!note]`, `Working notes`, or `[ASK JOE`. Print the titles dropped
2. **Drop** rows whose user prompt comes from `01-Blog/Drafts` or
   `01-Blog/Ideas` unless Joe whitelists them (**ASK JOE** with the list of
   titles: some drafts are his, some are scaffolds). The prompt does not carry
   the path, so join back to `corpus/MANIFEST.md` by title
3. **Run the employer-term scan again** on every surviving row, using the
   same list as `scripts/prep_corpus.py:70`. It should find nothing. If it
   finds anything, stop and tell Joe
4. **Chunk** any assistant text longer than ~1,500 tokens (use the nanochat
   tokenizer from `~/.cache/nanochat/tokenizer/tokenizer.pkl`, loaded the way
   `chat_local.py` sets up `sys.path`). Split on `## ` headings first, then
   on blank lines, so no chunk exceeds 1,500 tokens. Each chunk becomes its
   own row with the prompt "Write the section '<heading>' of a post titled
   '<title>'." for headed chunks, or "Continue the post '<title>'." for the
   rest
5. **Strip** leftover Obsidian syntax the first pass missed: `%%comments%%`,
   `^block-ids`, `#tags` at line ends, `> [!callout]` markers (keep the text
   under them if it is Joe's)
6. **Assert** the nanochat role alternation and that every row renders under
   2,048 tokens with mask=1 on the assistant tokens and an `<|assistant_end|>`
   at the end. Print the token histogram

Expected result: roughly 250–350 rows, ~190k tokens, none truncated.

## Step 2: report to Joe

`corpus/SCRUB_REPORT.md`: rows in, rows dropped by each rule with titles,
rows chunked, final count, token histogram, and the sentence "Employer-term
scan: 0 hits". Ask Joe to skim the dropped titles.

## Step 3: a tiny render check

```
cd my-llm
set PYTHONIOENCODING=utf-8
nanochat\.venv\Scripts\python.exe scripts\scrub_corpus.py --check
```

`--check` renders 3 random rows with `tokenizer.visualize_tokenization` and
prints them, so Joe can see green (trained) assistant tokens and red (masked)
prompt tokens.

## Result (2026-11-15)

243 documents in, 52 dropped, 191 kept, 15 chunked, **212 rows out, about
122,500 tokens**, longest row 1,524 tokens. Fewer tokens than the ~190k
expected, because two things turned up that this guide did not know about:

- **The 22 `03-Wiki` notes are LLM-written summaries** of other people's
  articles, not Joe's prose. Dropped, with one saved agent output
  (`V1 prod output`)
- **16 documents were in the corpus twice** (the vault copy and the website
  copy of the same post, or a review in both `blog/` and `books/`). The
  website copy is kept

All 10 `01-Blog/Ideas` notes are dropped too, as rule 2 says, pending Joe.
To keep any dropped document, add its title to `corpus/scrub_whitelist.txt`
and re-run. The 2,254 `<br/>` tags from Goodreads became paragraph breaks.

## Done when

- [x] `corpus/personal_sft_v2.jsonl` written, git-ignored (check `git status`)
- [x] `corpus/SCRUB_REPORT.md` written and Joe has approved the drops
      (2026-11-15)
- [x] Employer-term scan: 0 hits on the kept rows
- [x] No row over 2,048 rendered tokens
