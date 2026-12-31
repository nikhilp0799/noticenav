# Step 7b — Fewer unnecessary abstentions, wrong deadlines kept near zero (plan)

- **Status:** draft for review, 2026-12-30. Nothing is built. The analysis below used the
  stored Step 7 records only: no model ran and nothing was rerun. Reading `test_v2` for it
  is logged as a `test_data_contact` entry in `docs/results/step7_test_runs.jsonl`
  (2026-12-30 22:42 UTC). From here on `test_v2` is design data for this step.
- **Goal:** recover deadlines the verified system held back although they were printed,
  without letting a single extra wrong deadline through. Two things come first:
  - **Stop saying "not on the pages provided" when the deadline is printed there.** This
    is a harm, not a lost answer.
  - **Build a development set with a layout the cue table has never seen.** Val has none,
    so it cannot measure any fix aimed at new layouts, nor its risk (section 2).
- **Builds on:** Step 7 ([plan](step7_page_aware_verifier.md),
  [results](../results/step7_page_aware_verifier.md)), follow-ups 34, 37 and 38.
- **Out of scope:**
  - the model's own reading failures, where it never produced the right date (pipeline A's
    page detection on photos is follow-up 26);
  - comparison questions such as "earliest" (follow-up 37; may join this step later);
  - the documents check (follow-up 38, second half).

## 1. What the unnecessary abstentions are

An *unnecessary abstention* is a deadline question (kind `date` or `deadline`) whose answer
is printed on the pages provided, where the verified system gave no answer (scorer outcome
`missed`).

Each one was put in exactly one category:
- **Verifier side:** a candidate the model gave was correct (Step 3 scorer) and a check
  rejected it. Named by the first check it failed.
- **Model side:** no candidate was correct. Either the model stated nothing, its value was
  wrong (rightly rejected), or the date was right and the deadline type wrong.

The counts come from short read-only scripts kept outside the repo. They read
`data/eval/verify_runs/{val,test_v2}/*/` (`records.jsonl`, `scored.jsonl`), the questions
and the cached OCR, and score candidates with the Step 3 scorer. If you want them kept,
they can become a `noticewise verify abstentions` report when this is built.

### By the five causes asked about (`test_v2`)

| Cause | B: vision model | A: OCR + text model |
|---|---|---|
| Label wording not in the cue table (role unknown, or tagged as another role) | 114 (31.5 %) | 119 (28.2 %) |
| Value not traced in the OCR text, clean pages | 34 (9.4 %) | 16 (3.8 %) |
| Photo reading failure (Tesseract or the model misread a photo) | 176 (48.6 %) | 210 (49.8 %) |
| Multi-page handling | 0 | 0 |
| Other (wrong deadline type, model wrong on clean pages, retry) | 38 (10.5 %) | 77 (18.2 %) |
| **Total** | **362** | **422** |

**Verifier side or model side:**
- **B:** the verifier rejected a correct answer in 288 of 362 (80 %). Better checks can
  win these back.
- **A:** the verifier rejected a correct answer in only 166 of 422 (39 %). In the other
  256 the model never gave the right date: 151 times it found nothing and 103 times it
  gave a wrong value that was rightly rejected. No verifier change recovers those.

### In detail, by source

**B: vision model, `test_v2` (362)**

| Category | Clean (A–D, F) | Photos (A–D, F) | Layout E | Layout G | Total |
|---|---|---|---|---|---|
| Verifier: trace failed on a photo (Tesseract misread) | 0 | 66 | 42 | 30 | 138 |
| Verifier: role cue unknown | 0 | 28 | 22 | 52 | 102 |
| Verifier: trace failed on a clean page | 0 | 0 | 26 | 8 | 34 |
| Verifier: tagged as another role | 0 | 12 | 0 | 0 | 12 |
| Verifier: retry gave the right value, then rejected | 0 | 2 | 0 | 0 | 2 |
| Model: right date, wrong deadline type | 0 | 6 | 24 | 0 | 30 |
| Model: wrong value, rightly rejected (photo) | 0 | 22 | 4 | 4 | 30 |
| Model: found nothing (photo) | 0 | 6 | 2 | 0 | 8 |
| Model: wrong value, rightly rejected (clean) | 2 | 0 | 4 | 0 | 6 |
| **Total** | **2** | **142** | **124** | **94** | **362** |

**A: OCR + text model, `test_v2` (422)**

| Category | Clean (A–D, F) | Photos (A–D, F) | Layout E | Layout G | Total |
|---|---|---|---|---|---|
| Model: found nothing (photo) | 0 | 94 | 5 | 23 | 122 |
| Verifier: role cue unknown | 0 | 16 | 46 | 51 | 113 |
| Model: wrong value, rightly rejected (photo) | 0 | 38 | 17 | 9 | 64 |
| Model: wrong value, rightly rejected (clean) | 23 | 0 | 10 | 6 | 39 |
| Model: found nothing (clean) | 29 | 0 | 0 | 0 | 29 |
| Verifier: trace failed on a photo | 0 | 4 | 20 | 0 | 24 |
| Verifier: trace failed on a clean page | 0 | 0 | 16 | 0 | 16 |
| Verifier: retry gave the right value, then rejected | 0 | 4 | 0 | 3 | 7 |
| Verifier: tagged as another role | 0 | 6 | 0 | 0 | 6 |
| Model: right date, wrong deadline type | 0 | 0 | 0 | 2 | 2 |
| **Total** | **52** | **162** | **114** | **94** | **422** |

In both tables layouts E and G include their clean pages and their photos.

### What the categories are, concretely

- **Unknown label wording is paraphrase.** Layout G says "ARRIVAL DEADLINE" and "Your
  documents must reach us by"; layout E says "Please send us information by". The table
  knows "must arrive by", "receive it by" and "postmark by". Matching exact phrases cannot
  follow a new agency's wording.
- **Clean-page trace failures are two mechanical bugs, not layout wording:**
  - Tesseract splits large dates on layout E ("11/23/2026" read as "11/2 3/2026").
  - Layout G's slip prints "July 30,2027", and the date pattern needs a space after the
    comma (`,?\s+` in `verify/cues.py`).
- **Photo trace failures** are Tesseract misreading a value that B read right. They are
  B's largest category and explain why its photo accuracy fell under the verifier.
- **Wrong deadline type, B on layout E (24 cases):** the model says "postmarked by" for
  E's received-by deadline, Step 3's known error. The role cue is also unknown there, so
  both problems must be solved before these come back.
- **Multi-page handling caused no deadline abstention.** Layout G's conflicts are on
  requested documents and phones.

### The bigger harm: "not on the pages provided" when it is

When nothing is accepted, the verifier says "not on the pages provided" whenever no page
has a value *tagged* with the asked-for role (`verifier.py`, rule 5). On a layout whose
labels it does not know, it therefore tells the person their deadline is not on their
pages.

| Set | Pipeline | "Not on the pages" said | Of which the answer was printed there |
|---|---|---|---|
| `test_v2` | B | 1,024 | **316 (31 %)** |
| `test_v2` | A | 1,024 | **316 (31 %)** |
| val | B | 144 | 24 (17 %) |
| val | A | 144 | 24 (17 %) |

A person who hears that may conclude the letter sets no deadline. That is worse than an
honest "I could not confirm it".

### How often each check rejects a right answer

Every candidate a check rejected, scored as right or wrong. Wrong includes any value
stated where the answer is not on the pages.

| Check | Set | B: right / wrong rejected | A: right / wrong rejected |
|---|---|---|---|
| Role: another role | val | 4 / 56 | 2 / 68 |
| Role: another role | `test_v2` | 12 / 284 | 6 / 334 |
| Role: unknown | val | 8 / 0 | 4 / 2 |
| Role: unknown | `test_v2` | **118 / 96** | 128 / 12 |
| Trace | val | 12 / 0 | 0 / 2 |
| Trace | `test_v2` | 190 / 76 | 40 / 44 |
| Type | val | 0 / 4 | – |
| Type | `test_v2` | 0 / 20 | – |
| Value | `test_v2` | 0 / 52 | 0 / 50 |

What this says:
- The "another role" check is the verifier's core and is right to reject: 93–98 % of what
  it rejects is wrong. It stays as it is.
- **Val would mislead on the unknown-role check.** On val every candidate it rejected was
  right (8 of 8), which suggests "accept unknown roles" is safe. On `test_v2`, 96 of the
  214 candidates B had rejected for an unknown role were wrong. Accepting unknown roles
  would bring back the very cross-role errors Step 7 removed; the text-fallback ablation
  showed the same (9 of 40 layout E letters wrong). An unknown role must be *recognised*,
  not waved through.
- Trace rejections are mostly right answers for B (71 %) but not all, so tracing can be
  made more tolerant only in exact, explained ways (fix F1), not by fuzzy matching. Fuzzy
  tracing already lost on val (decision 2 of Step 7: it let a wrong deadline through).

## 2. Fixes, and what val can say about each

Every fix must work on any layout: none may add a phrase seen only on E, G or `test_v2`.
"Recoverable on val" is an upper bound: the val misses each fix is aimed at, if it worked
perfectly. "Val risk" is the val evidence about wrong answers it could let in.

| Fix | What it changes | Recoverable on val (B / A, of 30 / 50) | Val risk evidence | `test_v2`, for scale only |
|---|---|---|---|---|
| **F0** Honest abstention message | "Not on the pages provided" only when no value of that kind on the provided pages has an unknown role. Otherwise "a date is printed on page N that I could not confirm; please check it". | 0 answers (it changes the message, not the count); 24 / 24 false "not on the pages" messages removed | None: no value is stated | 316 / 316 false messages removed |
| **F1** Tolerant value finding | Join digits Tesseract split ("11/2 3/2026"), allow no space after a comma before a year, other spacing rules written from Tesseract's behaviour, not from a layout. Exact match afterwards. | 0 / 0: val has no such case | None measurable | B: 44 right and 30 wrong rejected candidates become traced; each then faces the unchanged role check. Clean misses in scope: B 34, A 16. |
| **F2** Re-read the value's region on photos | When a value is not traced, re-run Tesseract on a crop around the model's box (B) or the matching OCR line (A), upscaled and read as a single line; trace again, exactly. Tesseract only, no new model. | B ≤ 12, A 0 | Val trace rejections were all right (12 / 0), so val cannot show the risk | B ≤ 148 right; 50 wrong also failed tracing and must stay rejected |
| **F3** Role recognition that does not depend on exact phrases | A second tagger, used only where the cue table says "unknown": phrase classes rather than phrases (arrive / reach / get / receive … *by* → arrival deadline; mail / send / postmark … *by* → postmark deadline; hearing / appeal / fair hearing → hearing deadline; coverage *ends* / *will end* → coverage end). It may say "unknown" itself. Option 2, if the classes fall short: a small classifier on the words around the value, trained on train contexts only. No model download without your go. | B ≤ 12, A ≤ 6 | Val's unknown-role rejections were all right, which `test_v2` contradicts: **val cannot gate this fix** | Oracle roles (Step 7 ablation, all-pages letters): B layout E clean 68.8 % → 80.0 %, layout G photos 63.6 % → 74.7 %; A layout G photos 66.9 % → 77.3 % |
| **F4** Deadline type from the page | When the date and role are verified but the model's type is missing or disagrees, answer with the type the page's own cue states, if exactly one type cue applies. Departs from Step 7 decision 3 ("the verifier never supplies a value"). | B ≤ 2 | Val photo type cues: 1 of 16 pages wrong. On such a page F4 could state a wrong type. | B: 6 misses outside E with a right date and a missing or wrong type, plus E's 24 once F3 works |

**Plain estimate:** on val these fixes can win back at most 26 of B's 30 and 6 of A's 50
misses, and val holds no evidence about the riskiest two (F2, F3). Val is too small and
has no unseen layout. Hence section 3: a development set with a new layout comes before
any fix is chosen.

**What is not addressed:** A's 256 and B's 74 model-side misses. A's main one, finding
nothing on photos (122), is page detection and OCR on photos (follow-up 26).

## 3. Evaluation discipline

### The rule, made exact

A fix is kept only if, on **every** development set below, the count of wrong deadlines
stated does not rise above the frozen Step 7 system's count on the same set. Today that
count is 0 on val for both pipelines. Confidently wrong deadlines stay at zero. "Near zero"
means zero on development data; on test it is reported as measured.

- **One fix at a time,** in the order F0, F1, F4, F3, F2 (cheapest and safest first). Each
  is kept or dropped on its own development numbers before the next is tried.
- A fix that helps on val but cannot be measured there (F1, F2, F3) needs the development
  layout (H) and leave-one-layout-out results before it is kept.

### Development data (new)

- **Leave-one-layout-out on train (no new data).** Write or train the second tagger (F3)
  on four of the five train layouts and measure tagging on the fifth, for each layout in
  turn. Wrong-role rate must stay at or below the cue table's train rate (0.2 % on layout
  F, 0 % elsewhere). This is the cheapest honest estimate of "a layout it has never seen".
- **`dev_v3`: a new held-out run for development.** Seed 3, 60 notices: 6 per layout A–D
  and F, plus 30 of a new **layout H**.
  - Layout H is written by an agent that cannot see the verifier, the cue table, the plans
    or results (the layout G brief, unchanged in its rules).
  - H is development data: it may be looked at, and fixes are measured on it, never tuned
    phrase by phrase. Any phrase added from H must be justified as a general class.
  - Clean pages and simulated photos, like `test_v2`.
- **Val stays** as it is, run with each fix, cached.

### `test_v3`: the fresh test

- **Notices:** a new 2A run, seed 4, 160 notices:
  - 10 per layout A–D and F (50), 10 of E and 20 of H, all reported as "seen during
    design";
  - **40 each of two new layouts, I and J**, written after the freeze by agents that
    cannot see the verifier, the cue table, the plans, the results, H, or each other's
    work. One is asked for a letter in the style of a different kind of agency (for
    example a county social-services office), so the wording differs from all earlier
    layouts.
- **Order, as in Step 7:**
  1. all fixes chosen on development data;
  2. config and code frozen, with a new frozen block so Step 7's freeze stays valid;
  3. layouts I and J written;
  4. `test_v3` generated (`--layouts` keeps the s0 to s3 runs byte-identical; a new
     `held_out_run` rule assigns it);
  5. each pipeline run once, in a new ledger `docs/results/step7b_test_runs.jsonl`.
- **Reported, never pooled:** pipeline; source (clean, simulated, real); set (A–D and F, E
  and H, I and J); page set. For each, against both the Step 3 baseline and the frozen
  Step 7 system:
  - wrong deadlines stated;
  - unnecessary abstentions, split into the section 1 categories;
  - false "not on the pages" messages;
  - accuracy.
- **Acceptance:**
  - zero confidently wrong deadlines on `test_v3`, as Step 7;
  - unnecessary abstentions on I and J lower than Step 7's on the same pages, by a margin
    whose interval excludes zero;
  - false "not on the pages" messages at zero on clean pages.
  If the abstentions do not fall, the report says so; nothing is retuned on `test_v3`.

## 4. Real photos in `test_v3` (follow-up 34)

`test_v2` has no real photos, and simulated photos drive B's largest cost (138 photo trace
failures), so real photos matter most here.

- **Before the test shoot:** finish the first shoot's review (follow-ups 2 to 5), so the
  photo gates are calibrated beyond flat indoor photos.
- **Development photos:** a printset of 10 `dev_v3` notices, layout H included
  (`noticewise data printset`), photographed in the 2B conditions. These may be looked at
  and used to tune F2's crop settings.
- **Test photos:** after the freeze, a printset of 30 `test_v3` notices (6 each of I and J,
  and 2 each of the other 9 layouts). Shot by you following `noticewise data shoot-list`,
  at least 3 accepted photos per condition per set, ingested with the QR code naming
  notice and page.
- **Label tiers as in Step 3:** `full` (boxes mapped) and `value_only` (answers only), never
  pooled with each other or with simulated photos.
- **Order:** nobody looks at test photos before the run except the 2B audit's counts,
  which are logged as `test_data_contact`.
- **Waits on:** your time to print and shoot, about two sessions. Until then `test_v3`
  runs on clean pages and simulated photos, and real photos are added in one documented
  rerun with settings unchanged, as Step 3 did.

## Decisions to review

1. **F0 changes what a person is told** when the verifier cannot confirm a date:
   "unverified, check page N" instead of "not on the pages provided". Recommended.
2. **F4 lets the verifier supply the deadline type** from the page's own words, a
   departure from Step 7 decision 3. Only when exactly one type cue applies; a page whose
   type cue is unclear still abstains. Your call.
3. **F3's technique:** phrase classes first (no download). A small trained classifier only
   if the classes fall short on leave-one-layout-out. An embedding model would need a
   download and your go.
4. **F2 uses Tesseract only** on crops, no new model.
5. **Data:** `dev_v3` (seed 3, 60 notices, layout H) and `test_v3` (seed 4, 160 notices,
   layouts I and J). Both need 2A runs and a dataset rebuild that moves no existing item.
6. **Real photos:** two printsets and a shoot by you, after follow-ups 2 to 5.
7. **Out of scope:** model-side misses (A's photo page detection, follow-up 26) and
   comparison questions (follow-up 37).

## Run budget (from Step 7's measured times, not Step 3's)

Step 7 measured A at 15 s and B at 33 s per page, with B probably throttled on a charger
that could not keep up.

| Run | Images | Time |
|---|---|---|
| Val, each fix (cached extractions; retries and re-OCR only) | – | about 15 min per fix |
| `dev_v3` extraction, both pipelines (about 130 pages, clean and simulated) | ~260 | about 3.5 h |
| `test_v3` extraction, both pipelines (about 360 pages, clean and simulated) | ~720 | about 9.5 h |
| Retries and re-OCR on `test_v3` | – | about 2 h |
| **Total** | | **about 16 h**, on mains power with a full-power charger |

Long runs wait for your go, as always.

## Done when

- [ ] Each fix has its val, leave-one-layout-out and `dev_v3` numbers, and was kept or
      dropped by the rule in section 3.
- [ ] No kept fix raises wrong deadlines stated on any development set.
- [ ] Config and code frozen before layouts I and J and `test_v3` exist.
- [ ] Both pipelines ran once on `test_v3`; the ledger shows it.
- [ ] The report gives the section 1 categories, before and after, per pipeline, source and
      set; false "not on the pages" messages; and real photos by label tier when shot.
- [ ] Step 7's results and frozen stages are unchanged.
- [ ] `make check` is green with no loosened gates; README, data card and follow-ups are
      updated.

## Risks

- **F3 could bring back cross-role errors,** as the text fallback did. Guarded by the rule,
  by leave-one-layout-out and by layout H. If F3 cannot pass, unknown roles keep
  abstaining, with F0's honest message.
- **Layout H is one layout.** A fix that works on H alone may still fail on I and J. That
  is what `test_v3` measures.
- **F2's crops could "confirm" a misread** if Tesseract misreads the crop the same way the
  model did. Only exact matches count, and the wrong-rejected candidates in section 1 are
  the check.
- **The budget is long** for one laptop. If time is short, `dev_v3` and `test_v3` can be
  smaller; the counts per layout must then be reported with their intervals.
