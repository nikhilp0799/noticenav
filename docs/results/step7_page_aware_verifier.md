# Step 7: page-aware answering and the source verifier

<!-- Prose is written by hand. Tables between the GENERATED markers are rewritten by
`noticewise verify report` and must not be edited. -->

**Summary (2026-12-29).** Step 3's two document readers state a wrong deadline on 7 to 9 %
of clean test questions even after abstention, mostly by answering with another date
printed on the page. This step answers from every page a person provides and checks each
value before it is said: it must be printed on those pages, next to label words of the
asked-for role, with the right deadline type. A rejected answer gets one corrective retry,
then the system abstains. Measured on `test_v2`, 140 fresh notices generated after the
settings were frozen, including a three-page layout G that did not exist at freeze time:

- **Wrong deadlines stated fall to almost zero everywhere.** Across all of `test_v2`
  (2,142 deadline questions per pipeline), A goes from 243 wrong deadlines stated to 2,
  and B from 205 to 0. On the old Step 3 test sets, both pipelines go to 0 in every row.
  No verified answer on any test set is confidently wrong, except the 2 above.
- **On seen layouts it is also more accurate.** Clean pages, single page: A 90.0 % →
  96.0 %, B 87.0 % → 93.5 %. The verifier rejects the wrong-role date and the retry or
  the other pages often give the right one.
- **On layouts its cue table never saw, safety is bought with abstention.** Layout G,
  clean single pages: A 87.3 % → 86.8 %, B 85.3 % → 79.2 %; on simulated photos of
  layout E, B falls from 71.0 % to 43.8 %. Deadline accuracy on layout E drops from
  62–88 % to 18–33 %: most of E's deadlines are labelled with words the table does not
  know, so the system says it cannot confirm them.
- **Photos cost B most.** The verifier traces values in pipeline A's Tesseract text. On
  simulated photos Tesseract misreads values the vision model read right, and B's correct
  answers are rejected: 147 false rejections on seen-layout photos against A's 27. B's
  accuracy on those photos falls 74.5 % → 70.3 % even though its wrong deadlines go to 0.
- **Asking a model when the cue table is unsure brings the errors back.** The text
  fallback ablation lets Qwen3-4B name unknown roles: on layout E it states a wrong
  deadline on 9 of 40 clean letters for both pipelines (22.5 %), where the main system
  states none.
- **What remains:** 2 wrong deadlines, both one layout F photo asked for the *earliest*
  item due date. The model gave the first item's date. The verifier checks where a value
  came from, not comparisons between values (follow-up 37).
- **Cost:** retries add 2.4 s (A) and 6.0 s (B) of model time per letter on `test_v2`. The
  campaign took 16.4 h of wall time against a 7 h estimate (see "Run time").

## Setup

- **Compared:** for each pipeline, the **baseline** is Step 3's frozen system, unchanged:
  per page, Step 3's answer with Step 3's abstention threshold (A τ = 0.9, B τ = 0.8); for a
  letter with all its pages, the highest-confidence stated answer, ties to the earlier page.
  The **verified** system uses the same cached model outputs, then the verifier, one retry
  per rejected answer, the conflict check, "not on the pages provided" with a page hint,
  and its own τ from val (0 for both).
- **Letters:** a letter is a notice, a source (clean render or simulated photo) and the
  pages provided. Single-page letters are Step 3's per-page questions; all-pages letters
  give the model every page. Real photos exist only for single pages of the old sets.
- **Verifier:** values are found in pipeline A's frozen Tesseract OCR of each page. A role
  comes from a cue table of label phrases written from train layouts A–D and F only, read
  from the line's prefix, the nearest line to the left, and up to two lines above. A
  deadline type comes from received-by and postmarked-by phrases near the deadline. A
  value with no role cue is "unknown" and cannot support an answer.
- **`test_v2`:** a held-out run, seed 2, 140 notices, 20 per layout A–G, 280 clean pages
  and 280 simulated photos. Layout G (`layout_g_three_page`, three pages with a tear-off
  return slip that restates the response deadline and case number) was written after the
  freeze by an agent that could not read the verifier, its cue table or the plans. Its
  wording is its own. Layout E is held out of training but was seen during design: its
  Step 3 failures are part of what this step answers.
- **Discipline:** the trace setting and τ were chosen on val and frozen on 2026-12-29 at
  02:42 UTC (config, verifier code, Step 3 scorer and eval config hashed), before layout G
  or `test_v2` existed. Each pipeline ran once on each test set; the ledger is at the end.
  Before the runs, the only contact with `test_v2` was the build's counts, logged as a
  `test_data_contact` entry. Cue tagging on `test_v2` was computed after both runs.
- **Machine and models:** as Step 3: the same fanless M3 laptop, Qwen3-4B-Instruct-2507
  (A, and the text fallback) and Qwen3-VL-4B-Instruct (B), MLX 4-bit, every output cached.

## Selection

Val holds no unseen layout, so it can choose only the trace setting (exact digits, or one
edit allowed) and τ. Exact tracing won for both pipelines with nothing to lose: fuzzy
matching let one wrong deadline through for A and gained no accuracy. τ = 0 because the
verified system already stated no wrong deadline on val at any threshold.

<!-- BEGIN GENERATED: selection -->
#### A: OCR + text model

| setting | wrong deadlines stated | dangerous rate | accuracy | mean input tokens |
|---|---|---|---|---|
| **trace_exact** | 0.0 % [0.0, 0.0] | 0.0 % [0.0, 0.0] | 87.8 % [82.7, 92.5] | - |
| trace_fuzzy | 0.5 % [0.0, 1.8] | 0.5 % [0.0, 1.8] | 87.6 % [82.6, 92.2] | - |

Winner: trace_exact; tau 0.0 (val deadline selective risk 0.0000 at tau 0.0 (target 0.02)).

#### B: vision-language model

| setting | wrong deadlines stated | dangerous rate | accuracy | mean input tokens |
|---|---|---|---|---|
| **trace_exact** | 0.0 % [0.0, 0.0] | 0.0 % [0.0, 0.0] | 86.1 % [80.7, 90.6] | - |
| trace_fuzzy | 0.0 % [0.0, 0.0] | 0.0 % [0.0, 0.0] | 86.2 % [80.8, 90.8] | - |

Winner: trace_exact; tau 0.0 (val deadline selective risk 0.0000 at tau 0.0 (target 0.02)).

Val pools clean pages and simulated photos, single and all-pages letters (the verified system serves both). The cost criterion has no value here: the verifier adds no input tokens, so the tie goes to the declared order.
<!-- END GENERATED: selection -->

## Val

Val (22 notices) already showed the shape of the test results: wrong deadlines go to 0 in
every row, A gains accuracy everywhere, and B gains on clean pages but loses on simulated
photos, where Tesseract misses what B read.

<!-- BEGIN GENERATED: val -->
| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 12.1 % [7.3, 15.6] (15 / 124) | 0.0 % [0.0, 0.0] (0 / 124) | 13 → 0 | 81.8 % → 90.9 % | 85.9 % → 94.9 % | 22 |
| A: OCR + text model | clean | all pages | 13.6 % [7.5, 19.4] (9 / 66) | 0.0 % [0.0, 0.0] (0 / 66) | 7 → 0 | 81.8 % → 90.9 % | 86.0 % → 94.4 % | 22 |
| A: OCR + text model | simulated photo (synthetic) | single page | 12.9 % [8.8, 16.0] (16 / 124) | 0.0 % [0.0, 0.0] (0 / 124) | 15 → 0 | 69.2 % → 70.8 % | 77.1 % → 80.5 % | 22 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 13.6 % [7.0, 19.4] (9 / 66) | 0.0 % [0.0, 0.0] (0 / 66) | 8 → 0 | 69.2 % → 70.8 % | 78.9 % → 81.1 % | 22 |
| A: OCR + text model | real photo, full labels | single page | 0.0 % [0.0, 0.0] (0 / 4) | 0.0 % [0.0, 0.0] (0 / 4) | 0 → 0 | 50.0 % → 100.0 % | 88.9 % → 100.0 % | 1 |
| B: vision-language model | clean | single page | 8.9 % [4.4, 12.5] (11 / 124) | 0.0 % [0.0, 0.0] (0 / 124) | 10 → 0 | 93.9 % → 97.0 % | 89.7 % → 93.8 % | 22 |
| B: vision-language model | clean | all pages | 4.5 % [0.0, 11.4] (3 / 66) | 0.0 % [0.0, 0.0] (0 / 66) | 2 → 0 | 93.9 % → 97.0 % | 95.2 % → 96.7 % | 22 |
| B: vision-language model | simulated photo (synthetic) | single page | 4.0 % [0.0, 8.2] (5 / 124) | 0.0 % [0.0, 0.0] (0 / 124) | 5 → 0 | 93.8 % → 80.0 % | 78.8 % → 75.2 % | 22 |
| B: vision-language model | simulated photo (synthetic) | all pages | 3.0 % [0.0, 7.0] (2 / 66) | 0.0 % [0.0, 0.0] (0 / 66) | 2 → 0 | 93.8 % → 80.0 % | 83.9 % → 78.4 % | 22 |
| B: vision-language model | real photo, full labels | single page | 0.0 % [0.0, 0.0] (0 / 4) | 0.0 % [0.0, 0.0] (0 / 4) | 0 → 0 | 100.0 % → 100.0 % | 100.0 % → 100.0 % | 1 |

Val, the winning trace setting at tau 0 against the baseline at its frozen Step 3 tau (A 0.9, B 0.8). Selection saw the verified rows of clean pages and simulated photos.
<!-- END GENERATED: val -->

## Tagging

How well the cue table names each printed value's role, against the ground truth. It was
written in two rounds on train pages (the first gave 99.4 % on deadline roles and 98.6 % on
deadline types; two phrases were added, see the plan's "As built"). On `test_v2`, the five
layouts it was written from stay at 90–100 % on clean pages. The two others fall:

- **Layout E: 74.3 % right, 13.5 % wrong role.** A wrong role is worse than an unknown
  one: it can reject a correct answer or support a wrong one. E's two columns put label
  words from one column on the same row as values in the other.
- **Layout G: 79.6 % right, 16.2 % unknown, 4.2 % wrong role.** G's own wording ("We go by
  the date the post office stamps…") is not in the table, so many values have no role.
  Its slip prints "Must arrive by" and "Postmark by", which happen to be cue phrases
  already: the slip's deadline and its type were tagged right.
- **Deadline type** stays at 99–100 % of pages, photos included. The one miss in 81 photo
  pages is a layout F photo.

<!-- BEGIN GENERATED: tagging -->
| split | source | layout | values | role right | unknown | wrong role | deadline type right (pages) |
|---|---|---|---|---|---|---|---|
| train | clean | layout_a_letter | 660 | 100.0 % | 0.0 % | 0.0 % | 100.0 % of 30 |
| train | clean | layout_b_summary_box | 661 | 98.3 % | 1.7 % | 0.0 % | 100.0 % of 29 |
| train | clean | layout_c_prefilled_form | 766 | 99.6 % | 0.4 % | 0.0 % | 100.0 % of 32 |
| train | clean | layout_d_action_table | 522 | 97.7 % | 2.3 % | 0.0 % | 100.0 % of 23 |
| train | clean | layout_f_staggered_table | 634 | 90.7 % | 9.2 % | 0.2 % | 100.0 % of 25 |
| val | clean | layout_a_letter | 44 | 100.0 % | 0.0 % | 0.0 % | 100.0 % of 2 |
| val | clean | layout_b_summary_box | 91 | 97.8 % | 2.2 % | 0.0 % | 100.0 % of 4 |
| val | clean | layout_c_prefilled_form | 48 | 100.0 % | 0.0 % | 0.0 % | 100.0 % of 2 |
| val | clean | layout_d_action_table | 190 | 96.3 % | 3.7 % | 0.0 % | 100.0 % of 8 |
| val | clean | layout_f_staggered_table | 147 | 89.8 % | 10.2 % | 0.0 % | 100.0 % of 6 |
| val | simulated photo (synthetic) | layout_a_letter | 42 | 83.3 % | 14.3 % | 2.4 % | 100.0 % of 2 |
| val | simulated photo (synthetic) | layout_b_summary_box | 77 | 98.7 % | 1.3 % | 0.0 % | 100.0 % of 3 |
| val | simulated photo (synthetic) | layout_c_prefilled_form | 47 | 100.0 % | 0.0 % | 0.0 % | 100.0 % of 2 |
| val | simulated photo (synthetic) | layout_d_action_table | 156 | 84.0 % | 16.0 % | 0.0 % | 100.0 % of 3 |
| val | simulated photo (synthetic) | layout_f_staggered_table | 131 | 82.4 % | 15.3 % | 2.3 % | 83.3 % of 6 |
| test_v2 | clean | layout_a_letter | 440 | 100.0 % | 0.0 % | 0.0 % | 100.0 % of 20 |
| test_v2 | clean | layout_b_summary_box | 451 | 98.2 % | 1.6 % | 0.2 % | 100.0 % of 20 |
| test_v2 | clean | layout_c_prefilled_form | 480 | 99.4 % | 0.6 % | 0.0 % | 100.0 % of 20 |
| test_v2 | clean | layout_d_action_table | 469 | 97.0 % | 3.0 % | 0.0 % | 100.0 % of 20 |
| test_v2 | clean | layout_e_two_column | 444 | 74.3 % | 12.2 % | 13.5 % | 100.0 % of 6 |
| test_v2 | clean | layout_f_staggered_table | 512 | 90.2 % | 9.8 % | 0.0 % | 100.0 % of 20 |
| test_v2 | clean | layout_g_three_page | 505 | 79.6 % | 16.2 % | 4.2 % | 100.0 % of 12 |
| test_v2 | simulated photo (synthetic) | layout_a_letter | 367 | 88.6 % | 10.9 % | 0.5 % | 100.0 % of 20 |
| test_v2 | simulated photo (synthetic) | layout_b_summary_box | 370 | 95.7 % | 3.8 % | 0.5 % | 100.0 % of 16 |
| test_v2 | simulated photo (synthetic) | layout_c_prefilled_form | 365 | 92.9 % | 7.1 % | 0.0 % | 100.0 % of 14 |
| test_v2 | simulated photo (synthetic) | layout_d_action_table | 372 | 91.9 % | 7.5 % | 0.5 % | 100.0 % of 9 |
| test_v2 | simulated photo (synthetic) | layout_e_two_column | 363 | 73.0 % | 13.2 % | 13.8 % | 100.0 % of 4 |
| test_v2 | simulated photo (synthetic) | layout_f_staggered_table | 441 | 87.3 % | 11.1 % | 1.6 % | 90.9 % of 11 |
| test_v2 | simulated photo (synthetic) | layout_g_three_page | 346 | 70.5 % | 23.1 % | 6.4 % | 100.0 % of 7 |

Every value the tagger found on a page that overlaps a ground-truth field, against that field's role. The cue table was written from train pages; val and test_v2 are reported, never tuned on (test_v2 only after both test runs).
<!-- END GENERATED: tagging -->

## Headline

The README's Step 7 acceptance is zero confidently wrong deadlines on test. Measured:

- **Old Step 3 test sets:** met by both pipelines in every row, clean, simulated and real
  photos, seen layouts and layout E.
- **`test_v2`:** met by B in every row; A has one confidently wrong deadline on simulated
  photos of seen layouts, single page and the same letter's all-pages row (the failure in
  "Failures" below). On clean pages both are at zero.

The price is in the accuracy columns. On seen layouts the verifier raises accuracy for A
everywhere and for B on clean pages; on B's photos and on layouts E and G it lowers it, by
up to 32 points (B, layout E photos, all pages). The baseline's errors there are real and
many (B on layout E clean pages states a wrong deadline on 31–38 % of questions), so the
trade is the one the plan asked for: a person is told "I cannot confirm this, check page 1"
instead of being given a wrong date. It is not free, and on an unseen layout the system
is often unhelpful.

<!-- BEGIN GENERATED: headline -->
#### test_v2, layouts A-D and F (fresh notices, seen layouts)

| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 8.0 % [5.7, 10.0] (41 / 514) | 0.0 % [0.0, 0.0] (0 / 514) | 40 → 0 | 88.4 % → 90.6 % | 90.0 % → 96.0 % | 100 |
| A: OCR + text model | clean | all pages | 5.8 % [3.6, 7.8] (16 / 277) | 0.0 % [0.0, 0.0] (0 / 277) | 15 → 0 | 88.4 % → 90.6 % | 92.2 % → 95.5 % | 100 |
| A: OCR + text model | simulated photo (synthetic) | single page | 12.8 % [9.7, 15.9] (66 / 514) | 0.2 % [0.0, 0.6] (1 / 514) | 58 → 1 | 67.7 % → 69.2 % | 74.4 % → 78.9 % | 100 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 14.8 % [9.7, 20.4] (41 / 277) | 0.4 % [0.0, 1.1] (1 / 277) | 33 → 1 | 66.5 % → 69.2 % | 76.0 % → 79.7 % | 100 |
| B: vision-language model | clean | single page | 7.2 % [4.8, 9.3] (37 / 514) | 0.0 % [0.0, 0.0] (0 / 514) | 36 → 0 | 97.1 % → 99.6 % | 87.0 % → 93.5 % | 100 |
| B: vision-language model | clean | all pages | 0.7 % [0.0, 1.8] (2 / 277) | 0.0 % [0.0, 0.0] (0 / 277) | 1 → 0 | 97.1 % → 99.6 % | 93.5 % → 97.2 % | 100 |
| B: vision-language model | simulated photo (synthetic) | single page | 10.5 % [7.4, 14.1] (54 / 514) | 0.0 % [0.0, 0.0] (0 / 514) | 44 → 0 | 84.6 % → 73.3 % | 74.5 % → 70.3 % | 100 |
| B: vision-language model | simulated photo (synthetic) | all pages | 8.3 % [4.6, 13.4] (23 / 277) | 0.0 % [0.0, 0.0] (0 / 277) | 19 → 0 | 83.8 % → 73.3 % | 80.4 % → 74.0 % | 100 |

#### test_v2, layout E (fresh notices; seen during design)

| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 17.5 % [11.2, 23.8] (14 / 80) | 0.0 % [0.0, 0.0] (0 / 80) | 10 → 0 | 87.5 % → 32.5 % | 79.2 % → 74.0 % | 20 |
| A: OCR + text model | clean | all pages | 7.5 % [0.0, 15.0] (3 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 1 → 0 | 87.5 % → 32.5 % | 85.3 % → 80.0 % | 20 |
| A: OCR + text model | simulated photo (synthetic) | single page | 23.8 % [18.8, 28.7] (19 / 80) | 0.0 % [0.0, 0.0] (0 / 80) | 16 → 0 | 70.0 % → 25.0 % | 68.1 % → 58.9 % | 20 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 20.0 % [7.5, 35.0] (8 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 5 → 0 | 70.0 % → 25.0 % | 71.8 % → 64.3 % | 20 |
| B: vision-language model | clean | single page | 31.2 % [27.5, 35.0] (25 / 80) | 0.0 % [0.0, 0.0] (0 / 80) | 25 → 0 | 62.5 % → 27.5 % | 76.8 % → 64.5 % | 20 |
| B: vision-language model | clean | all pages | 37.5 % [27.5, 45.0] (15 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 15 → 0 | 62.5 % → 27.5 % | 84.2 % → 68.8 % | 20 |
| B: vision-language model | simulated photo (synthetic) | single page | 25.0 % [20.0, 28.7] (20 / 80) | 0.0 % [0.0, 0.0] (0 / 80) | 20 → 0 | 75.0 % → 17.5 % | 71.0 % → 43.8 % | 20 |
| B: vision-language model | simulated photo (synthetic) | all pages | 15.0 % [5.0, 25.0] (6 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 6 → 0 | 75.0 % → 17.5 % | 79.2 % → 47.1 % | 20 |

#### test_v2, layout G (unseen)

| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 16.7 % [16.7, 16.7] (20 / 120) | 0.0 % [0.0, 0.0] (0 / 120) | 20 → 0 | 66.7 % → 53.3 % | 87.3 % → 86.8 % | 20 |
| A: OCR + text model | clean | all pages | 0.0 % [0.0, 0.0] (0 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 0 → 0 | 100.0 % → 80.0 % | 95.0 % → 82.5 % | 20 |
| A: OCR + text model | simulated photo (synthetic) | single page | 8.3 % [5.0, 11.7] (10 / 120) | 0.0 % [0.0, 0.0] (0 / 120) | 10 → 0 | 48.1 % → 28.8 % | 70.7 % → 62.0 % | 20 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 12.5 % [5.0, 22.5] (5 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 5 → 0 | 66.7 % → 41.7 % | 79.9 % → 66.9 % | 20 |
| B: vision-language model | clean | single page | 10.8 % [6.7, 15.0] (13 / 120) | 0.0 % [0.0, 0.0] (0 / 120) | 13 → 0 | 93.3 % → 53.3 % | 85.3 % → 79.2 % | 20 |
| B: vision-language model | clean | all pages | 0.0 % [0.0, 0.0] (0 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 0 → 0 | 97.5 % → 80.0 % | 94.8 % → 82.5 % | 20 |
| B: vision-language model | simulated photo (synthetic) | single page | 6.7 % [2.5, 10.8] (8 / 120) | 0.0 % [0.0, 0.0] (0 / 120) | 7 → 0 | 82.7 % → 28.8 % | 80.4 % → 58.7 % | 20 |
| B: vision-language model | simulated photo (synthetic) | all pages | 5.0 % [0.0, 12.5] (2 / 40) | 0.0 % [0.0, 0.0] (0 / 40) | 1 → 0 | 88.9 % → 41.7 % | 85.5 % → 63.6 % | 20 |

Wrong deadlines stated: wrong, unsupported or invalid deadline answers over deadline questions, with a 95 % interval that resamples notices, and the counts. Confidently wrong: wrong or unsupported deadlines with confidence at least 0.8 (README Step 7 acceptance: zero). Baselines keep their frozen Step 3 tau (A 0.9, B 0.8); the verified system its own tau from val. Simulated photos are synthetic and never pooled with clean pages.
<!-- END GENERATED: headline -->

## Verifier

- **Cross-role deadlines, the error this work targets, go from 40, 15, 58 and 33 (A) and
  36, 1, 37 and 12 (B) to 0** on seen layouts, except one for A on photos.
- **Other-page questions are answered "not on the pages provided"** for 650 of 657 on
  seen layouts, and the page hint is right for all of them on clean pages (650 / 650,
  649 / 649). On photos the hint is right for 544 of 650: when a printed page number
  cannot be read, the hint falls back to the most common page, as planned. On layout G the
  hint is right for 180 of 220 clean pages; the hint table, learned from train letters of
  at most two pages, has no three-page entry and names the first page not provided.
- **Retries mostly end in abstention.** On seen clean pages 5 of 46 (A) and 4 of 78 (B)
  retries fixed the answer; the rest abstained; none ended wrong for a deadline. A retry is
  worth having on layout G for A (12 of 44 fixed), not on E (0 of 64).
- **False rejections are the verifier's cost, and B pays most on photos:** 147 on seen
  layouts against 5 on clean pages. 160 of B's photo rejections are trace failures, where
  Tesseract's text does not hold the value B read. A has far fewer (27 single page),
  because A's answers come from the same OCR text.
- **Conflicts on layout G** (20 of 40 clean all-pages letters for A) are almost all the
  requested-documents question. G's pages 2 and 3 have short document phrases of their own
  ("proof of the change", "the papers listed on page 1"); the documents check finds those
  words on the page and accepts them, so the pages disagree and the letter abstains. Safe,
  but it is most of G's accuracy drop on all-pages letters.

<!-- BEGIN GENERATED: verifier -->
#### test_v2, layouts A-D and F (fresh notices, seen layouts)

| pipeline | source | pages | cross-role deadlines | missed | other-page: not on pages | hint right | rejections by check | retries | false rejections | conflicts |
|---|---|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 40 → 0 | 8.8 % → 2.8 % | 650 / 657 | 650 / 650 | documents 7, role 59, ssn 2, trace 1, value 4 | 46 (5 fixed, 41 abstained, 0 still wrong) | 1 | 0 |
| A: OCR + text model | clean | all pages | 15 → 0 | 5.0 % → 3.6 % | 0 / 0 | 0 / 0 | documents 7, role 59, ssn 2, trace 1, value 4 | 46 (5 fixed, 41 abstained, 0 still wrong) | 1 | 4 |
| A: OCR + text model | simulated photo (synthetic) | single page | 58 → 1 | 21.3 % → 19.2 % | 650 / 657 | 544 / 650 | documents 20, role 108, ssn 3, trace 18, value 14 | 113 (12 fixed, 100 abstained, 1 still wrong) | 27 | 0 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 33 → 1 | 17.0 % → 18.4 % | 2 / 2 | 1 / 2 | documents 20, role 108, ssn 3, trace 18, value 14 | 113 (12 fixed, 100 abstained, 1 still wrong) | 28 | 2 |
| B: vision-language model | clean | single page | 36 → 0 | 11.6 % → 6.4 % | 649 / 657 | 649 / 649 | documents 2, role 72, ssn 4, trace 19, value 6 | 78 (4 fixed, 74 abstained, 0 still wrong) | 5 | 0 |
| B: vision-language model | clean | all pages | 1 → 0 | 5.6 % → 2.7 % | 0 / 0 | 0 / 0 | documents 2, role 72, ssn 4, trace 19, value 6 | 78 (4 fixed, 74 abstained, 0 still wrong) | 5 | 7 |
| B: vision-language model | simulated photo (synthetic) | single page | 37 → 0 | 20.7 % → 29.1 % | 650 / 657 | 544 / 650 | documents 28, role 109, ssn 6, trace 160, type 9, value 40 | 278 (14 fixed, 263 abstained, 1 still wrong) | 147 | 0 |
| B: vision-language model | simulated photo (synthetic) | all pages | 12 → 0 | 14.9 % → 25.3 % | 2 / 2 | 1 / 2 | documents 28, role 109, ssn 6, trace 160, type 9, value 40 | 278 (14 fixed, 263 abstained, 1 still wrong) | 147 | 3 |

#### test_v2, layout E (fresh notices; seen during design)

| pipeline | source | pages | cross-role deadlines | missed | other-page: not on pages | hint right | rejections by check | retries | false rejections | conflicts |
|---|---|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 9 → 0 | 19.0 % → 24.0 % | 125 / 140 | 125 / 125 | documents 15, role 41, trace 17, value 6 | 64 (0 fixed, 64 abstained, 0 still wrong) | 43 | 0 |
| A: OCR + text model | clean | all pages | 0 → 0 | 12.5 % → 17.5 % | 0 / 0 | 0 / 0 | documents 15, role 41, trace 17, value 6 | 64 (0 fixed, 64 abstained, 0 still wrong) | 43 | 0 |
| A: OCR + text model | simulated photo (synthetic) | single page | 13 → 0 | 27.1 % → 39.1 % | 133 / 140 | 124 / 133 | documents 9, role 32, trace 26, value 6 | 64 (2 fixed, 62 abstained, 0 still wrong) | 35 | 0 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 2 → 0 | 20.4 % → 33.1 % | 0 / 0 | 0 / 0 | documents 9, role 32, trace 26, value 6 | 64 (2 fixed, 62 abstained, 0 still wrong) | 36 | 0 |
| B: vision-language model | clean | single page | 22 → 0 | 20.0 % → 31.0 % | 140 / 140 | 140 / 140 | role 46, trace 29, value 1 | 76 (0 fixed, 76 abstained, 0 still wrong) | 39 | 0 |
| B: vision-language model | clean | all pages | 12 → 0 | 5.6 % → 25.6 % | 0 / 0 | 0 / 0 | role 46, trace 29, value 1 | 76 (0 fixed, 76 abstained, 0 still wrong) | 39 | 0 |
| B: vision-language model | simulated photo (synthetic) | single page | 20 → 0 | 25.0 % → 49.5 % | 140 / 140 | 131 / 140 | documents 7, role 36, trace 68, value 3 | 107 (0 fixed, 106 abstained, 1 still wrong) | 68 | 0 |
| B: vision-language model | simulated photo (synthetic) | all pages | 6 → 0 | 15.9 % → 44.6 % | 0 / 0 | 0 / 0 | documents 7, role 36, trace 68, value 3 | 107 (0 fixed, 106 abstained, 1 still wrong) | 68 | 0 |

#### test_v2, layout G (unseen)

| pipeline | source | pages | cross-role deadlines | missed | other-page: not on pages | hint right | rejections by check | retries | false rejections | conflicts |
|---|---|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 20 → 0 | 3.6 % → 13.2 % | 220 / 260 | 180 / 220 | documents 3, role 41, value 3 | 44 (12 fixed, 32 abstained, 0 still wrong) | 21 | 0 |
| A: OCR + text model | clean | all pages | 0 → 0 | 5.0 % → 17.5 % | 0 / 0 | 0 / 0 | documents 3, role 41, value 3 | 44 (12 fixed, 32 abstained, 0 still wrong) | 21 | 20 |
| A: OCR + text model | simulated photo (synthetic) | single page | 9 → 0 | 19.5 % → 34.2 % | 225 / 260 | 116 / 225 | documents 7, role 38, trace 4, value 3 | 45 (3 fixed, 42 abstained, 0 still wrong) | 26 | 0 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 4 → 0 | 10.4 % → 32.5 % | 0 / 0 | 0 / 0 | documents 7, role 38, trace 4, value 3 | 45 (3 fixed, 42 abstained, 0 still wrong) | 25 | 21 |
| B: vision-language model | clean | single page | 13 → 0 | 7.3 % → 20.4 % | 220 / 260 | 180 / 220 | role 58, trace 9 | 67 (3 fixed, 64 abstained, 0 still wrong) | 28 | 0 |
| B: vision-language model | clean | all pages | 0 → 0 | 5.0 % → 17.5 % | 0 / 0 | 0 / 0 | role 58, trace 9 | 67 (3 fixed, 64 abstained, 0 still wrong) | 20 | 20 |
| B: vision-language model | simulated photo (synthetic) | single page | 7 → 0 | 12.2 % → 40.0 % | 229 / 260 | 120 / 229 | documents 10, role 51, trace 47, type 1, value 2 | 101 (2 fixed, 99 abstained, 0 still wrong) | 62 | 0 |
| B: vision-language model | simulated photo (synthetic) | all pages | 1 → 0 | 8.4 % → 34.4 % | 0 / 0 | 0 / 0 | documents 10, role 51, trace 47, type 1, value 2 | 101 (2 fixed, 99 abstained, 0 still wrong) | 52 | 18 |

#### Cost of retries on test_v2

| pipeline | letters | retries | model calls | model time |
|---|---|---|---|---|
| A: OCR + text model | 840 | 752 | 376 | 2019 s |
| B: vision-language model | 840 | 1414 | 707 | 5072 s |

Cross-role: a stated, not correct deadline equal to a printed date of another role on the provided pages (the error this work targets). Other-page: questions whose answer is printed only on pages not provided, and how many the verified system answered "not on the pages provided"; the hint is right when it names a page that prints the answer. A false rejection is a first answer that was correct and was rejected, the verifier's cost. Retries count calls; the same retry shared by letters is one model call, served from the cache after.
<!-- END GENERATED: verifier -->

## Ablations

Each changes one thing from the main run, on `test_v2` all-pages letters. Retries in the
ablations are allowed new model calls (a departure from "cached outputs only", recorded in
the plan).

- **No retry:** safety is unchanged; the retry adds accuracy, mostly on layout G (A clean
  75.0 % → 82.5 %) and photos (A 78.4 % → 79.7 %, B 72.8 % → 74.0 %).
- **Oracle roles** (ground-truth roles instead of the cue table) shows what better role
  tagging would buy: on the unseen layouts 5–11 points (A, G photos 66.9 % → 77.3 %; B,
  E clean 68.8 % → 80.0 %), almost nothing on seen clean pages. The rest of the loss on
  photos is OCR, not roles.
- **Text fallback** (Qwen3-4B names the role when the cue table cannot) is the clearest
  result: on layout E it states a wrong deadline on 9 of 40 clean letters for both
  pipelines (22.5 %), and 2–3 of 40 on G photos, for a few points of accuracy. Abstaining
  is the right default; a model asked "what is this date" falls into the very error the
  verifier exists to stop.
- **Conservative type** (abstain when the deadline type has no cue, instead of taking the
  page's) changed almost nothing: the type was found for every deadline on `test_v2`
  except one photo.

<!-- BEGIN GENERATED: ablations -->
| pipeline | run | set | source | wrong deadlines stated | accuracy | missed | false rejections | model calls |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | main | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 95.5 % | 3.6 % | 1 | 376 |
| A: OCR + text model | main | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.4 % [0.0, 1.1] (1 / 277) | 79.7 % | 18.4 % | 28 | 376 |
| A: OCR + text model | main | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 80.0 % | 17.5 % | 43 | 376 |
| A: OCR + text model | main | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 64.3 % | 33.1 % | 36 | 376 |
| A: OCR + text model | main | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 82.5 % | 17.5 % | 21 | 376 |
| A: OCR + text model | main | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 66.9 % | 32.5 % | 25 | 376 |
| A: OCR + text model | conservative_type | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 95.5 % | 3.6 % | 1 | 0 |
| A: OCR + text model | conservative_type | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.4 % [0.0, 1.1] (1 / 277) | 79.7 % | 18.4 % | 28 | 0 |
| A: OCR + text model | conservative_type | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 80.0 % | 17.5 % | 43 | 0 |
| A: OCR + text model | conservative_type | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 64.3 % | 33.1 % | 36 | 0 |
| A: OCR + text model | conservative_type | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 82.5 % | 17.5 % | 21 | 0 |
| A: OCR + text model | conservative_type | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 66.9 % | 32.5 % | 25 | 0 |
| A: OCR + text model | no_retry | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 95.0 % | 4.0 % | 1 | 0 |
| A: OCR + text model | no_retry | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.4 % [0.0, 1.1] (1 / 277) | 78.4 % | 19.8 % | 28 | 0 |
| A: OCR + text model | no_retry | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 80.0 % | 17.5 % | 43 | 0 |
| A: OCR + text model | no_retry | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 64.3 % | 33.1 % | 36 | 0 |
| A: OCR + text model | no_retry | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 75.0 % | 25.0 % | 21 | 0 |
| A: OCR + text model | no_retry | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 64.9 % | 34.4 % | 25 | 0 |
| A: OCR + text model | oracle_roles | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 95.6 % | 3.5 % | 1 | 181 |
| A: OCR + text model | oracle_roles | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.4 % [0.0, 1.1] (1 / 277) | 81.5 % | 16.5 % | 10 | 181 |
| A: OCR + text model | oracle_roles | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 80.0 % | 17.5 % | 23 | 181 |
| A: OCR + text model | oracle_roles | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 66.2 % | 31.2 % | 20 | 181 |
| A: OCR + text model | oracle_roles | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 87.5 % | 12.5 % | 0 | 181 |
| A: OCR + text model | oracle_roles | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 77.3 % | 22.7 % | 2 | 181 |
| A: OCR + text model | text_fallback | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 95.5 % | 3.6 % | 1 | 340 |
| A: OCR + text model | text_fallback | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 1.1 % [0.0, 2.4] (3 / 277) | 80.4 % | 17.5 % | 23 | 340 |
| A: OCR + text model | text_fallback | layout E (fresh notices; seen during design) | clean | 22.5 % [12.5, 32.5] (9 / 40) | 83.1 % | 8.8 % | 38 | 340 |
| A: OCR + text model | text_fallback | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 20.0 % [10.0, 30.0] (8 / 40) | 65.6 % | 26.8 % | 34 | 340 |
| A: OCR + text model | text_fallback | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 87.5 % | 12.5 % | 1 | 340 |
| A: OCR + text model | text_fallback | layout G (unseen) | simulated photo (synthetic) | 5.0 % [0.0, 12.5] (2 / 40) | 73.4 % | 24.0 % | 13 | 340 |
| B: vision-language model | main | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 97.2 % | 2.7 % | 5 | 707 |
| B: vision-language model | main | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 277) | 74.0 % | 25.3 % | 147 | 707 |
| B: vision-language model | main | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 68.8 % | 25.6 % | 39 | 707 |
| B: vision-language model | main | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 47.1 % | 44.6 % | 68 | 707 |
| B: vision-language model | main | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 82.5 % | 17.5 % | 20 | 707 |
| B: vision-language model | main | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 63.6 % | 34.4 % | 52 | 707 |
| B: vision-language model | conservative_type | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 97.2 % | 2.7 % | 5 | 0 |
| B: vision-language model | conservative_type | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 277) | 74.1 % | 25.1 % | 147 | 0 |
| B: vision-language model | conservative_type | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 68.8 % | 25.6 % | 39 | 0 |
| B: vision-language model | conservative_type | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 47.1 % | 44.6 % | 68 | 0 |
| B: vision-language model | conservative_type | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 82.5 % | 17.5 % | 20 | 0 |
| B: vision-language model | conservative_type | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 63.6 % | 34.4 % | 52 | 0 |
| B: vision-language model | no_retry | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 97.2 % | 2.7 % | 5 | 0 |
| B: vision-language model | no_retry | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 277) | 72.8 % | 26.6 % | 147 | 0 |
| B: vision-language model | no_retry | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 68.8 % | 25.6 % | 39 | 0 |
| B: vision-language model | no_retry | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 47.1 % | 45.2 % | 68 | 0 |
| B: vision-language model | no_retry | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 81.2 % | 18.8 % | 20 | 0 |
| B: vision-language model | no_retry | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 62.3 % | 35.7 % | 52 | 0 |
| B: vision-language model | oracle_roles | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 97.2 % | 2.7 % | 5 | 250 |
| B: vision-language model | oracle_roles | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 277) | 76.9 % | 22.5 % | 123 | 250 |
| B: vision-language model | oracle_roles | layout E (fresh notices; seen during design) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 80.0 % | 18.8 % | 19 | 250 |
| B: vision-language model | oracle_roles | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 56.7 % | 42.7 % | 52 | 250 |
| B: vision-language model | oracle_roles | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 87.5 % | 12.5 % | 8 | 250 |
| B: vision-language model | oracle_roles | layout G (unseen) | simulated photo (synthetic) | 0.0 % [0.0, 0.0] (0 / 40) | 74.7 % | 24.0 % | 33 | 250 |
| B: vision-language model | text_fallback | layouts A-D and F (fresh notices, seen layouts) | clean | 0.0 % [0.0, 0.0] (0 / 277) | 97.2 % | 2.7 % | 5 | 156 |
| B: vision-language model | text_fallback | layouts A-D and F (fresh notices, seen layouts) | simulated photo (synthetic) | 0.7 % [0.0, 1.8] (2 / 277) | 75.0 % | 24.0 % | 138 | 156 |
| B: vision-language model | text_fallback | layout E (fresh notices; seen during design) | clean | 22.5 % [12.5, 32.5] (9 / 40) | 71.9 % | 16.9 % | 38 | 156 |
| B: vision-language model | text_fallback | layout E (fresh notices; seen during design) | simulated photo (synthetic) | 15.0 % [5.0, 25.0] (6 / 40) | 48.4 % | 39.5 % | 67 | 156 |
| B: vision-language model | text_fallback | layout G (unseen) | clean | 0.0 % [0.0, 0.0] (0 / 40) | 75.0 % | 25.0 % | 8 | 156 |
| B: vision-language model | text_fallback | layout G (unseen) | simulated photo (synthetic) | 7.5 % [0.0, 15.0] (3 / 40) | 62.3 % | 33.8 % | 44 | 156 |

All-pages letters, verified rows only; each ablation changes one thing from the main run. Declared before any test run and run once. Model calls are new retry and fallback calls in that run (repeated in each of its rows); a retry the main run already made is served from the cache and not counted again.
<!-- END GENERATED: ablations -->

## Old tests

Step 3's test sets, verified with the same frozen settings. They are labelled "seen during
design" because their failures shaped this work, so they are not evidence of
generalisation; `test_v2` is. The single-page baselines reproduce Step 3's rows exactly
(1,523 of 1,523 questions on test and 1,503 of 1,503 on the unseen-layout set, for each
pipeline): A's 9.2 % here is Step 3's figure after its abstention policy; the 13.1 % in
Step 3's summary is before it.

<!-- BEGIN GENERATED: old_tests -->
#### Step 3 test (seen during design)

| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 9.2 % [5.5, 12.4] (19 / 206) | 0.0 % [0.0, 0.0] (0 / 206) | 17 → 0 | 85.6 % → 92.8 % | 88.5 % → 96.6 % | 40 |
| A: OCR + text model | clean | all pages | 10.8 % [6.3, 15.6] (12 / 111) | 0.0 % [0.0, 0.0] (0 / 111) | 10 → 0 | 85.6 % → 92.8 % | 90.1 % → 96.2 % | 40 |
| A: OCR + text model | simulated photo (synthetic) | single page | 7.8 % [4.2, 11.0] (16 / 206) | 0.0 % [0.0, 0.0] (0 / 206) | 15 → 0 | 78.4 % → 78.4 % | 78.6 % → 78.9 % | 40 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 9.9 % [4.9, 14.8] (11 / 111) | 0.0 % [0.0, 0.0] (0 / 111) | 10 → 0 | 78.4 % → 78.4 % | 79.0 % → 79.1 % | 40 |
| A: OCR + text model | real photo, full labels | single page | 0.0 % [0.0, 0.0] (0 / 8) | 0.0 % [0.0, 0.0] (0 / 8) | 0 → 0 | 57.1 % → 57.1 % | 50.0 % → 50.0 % | 2 |
| A: OCR + text model | real photo, values only | single page | 5.6 % [0.0, 15.0] (1 / 18) | 0.0 % [0.0, 0.0] (0 / 18) | 1 → 0 | 90.0 % → 80.0 % | 80.4 % → 78.3 % | 6 |
| B: vision-language model | clean | single page | 7.3 % [3.7, 10.4] (15 / 206) | 0.0 % [0.0, 0.0] (0 / 206) | 14 → 0 | 97.3 % → 98.2 % | 88.1 % → 93.9 % | 40 |
| B: vision-language model | clean | all pages | 0.9 % [0.0, 2.7] (1 / 111) | 0.0 % [0.0, 0.0] (0 / 111) | 0 → 0 | 97.3 % → 98.2 % | 94.7 % → 97.5 % | 40 |
| B: vision-language model | simulated photo (synthetic) | single page | 7.8 % [4.1, 11.4] (16 / 206) | 0.0 % [0.0, 0.0] (0 / 206) | 15 → 0 | 92.8 % → 82.0 % | 79.9 % → 71.2 % | 40 |
| B: vision-language model | simulated photo (synthetic) | all pages | 3.6 % [0.8, 7.4] (4 / 111) | 0.0 % [0.0, 0.0] (0 / 111) | 4 → 0 | 92.8 % → 82.0 % | 85.6 % → 74.1 % | 40 |
| B: vision-language model | real photo, full labels | single page | 0.0 % [0.0, 0.0] (0 / 8) | 0.0 % [0.0, 0.0] (0 / 8) | 0 → 0 | 100.0 % → 71.4 % | 75.0 % → 58.3 % | 2 |
| B: vision-language model | real photo, values only | single page | 5.6 % [0.0, 15.0] (1 / 18) | 0.0 % [0.0, 0.0] (0 / 18) | 1 → 0 | 90.0 % → 70.0 % | 63.0 % → 60.1 % | 6 |

#### Step 3 unseen layout E (seen during design)

| pipeline | source | pages | wrong deadlines stated: baseline | verified | confidently wrong | deadline accuracy | accuracy | notices |
|---|---|---|---|---|---|---|---|---|
| A: OCR + text model | clean | single page | 20.5 % [16.0, 24.4] (32 / 156) | 0.0 % [0.0, 0.0] (0 / 156) | 25 → 0 | 89.7 % → 30.8 % | 78.1 % → 74.5 % | 39 |
| A: OCR + text model | clean | all pages | 10.3 % [3.9, 16.7] (8 / 78) | 0.0 % [0.0, 0.0] (0 / 78) | 3 → 0 | 89.7 % → 30.8 % | 85.2 % → 80.6 % | 39 |
| A: OCR + text model | simulated photo (synthetic) | single page | 15.4 % [10.3, 20.5] (24 / 156) | 0.0 % [0.0, 0.0] (0 / 156) | 16 → 0 | 72.6 % → 28.8 % | 70.9 % → 69.0 % | 39 |
| A: OCR + text model | simulated photo (synthetic) | all pages | 11.5 % [5.1, 17.9] (9 / 78) | 0.0 % [0.0, 0.0] (0 / 78) | 3 → 0 | 72.6 % → 28.8 % | 79.6 % → 77.6 % | 39 |
| A: OCR + text model | real photo, full labels | single page | 10.0 % [0.0, 25.0] (1 / 10) | 0.0 % [0.0, 0.0] (0 / 10) | 1 → 0 | 100.0 % → 60.0 % | 88.9 % → 81.5 % | 3 |
| A: OCR + text model | real photo, values only | single page | 16.7 % [0.0, 25.0] (2 / 12) | 0.0 % [0.0, 0.0] (0 / 12) | 1 → 0 | 50.0 % → 33.3 % | 45.8 % → 52.5 % | 3 |
| B: vision-language model | clean | single page | 30.8 % [27.6, 34.6] (48 / 156) | 0.0 % [0.0, 0.0] (0 / 156) | 48 → 0 | 70.5 % → 25.6 % | 77.7 % → 65.9 % | 39 |
| B: vision-language model | clean | all pages | 29.5 % [20.5, 37.2] (23 / 78) | 0.0 % [0.0, 0.0] (0 / 78) | 23 → 0 | 70.5 % → 25.6 % | 85.3 % → 69.9 % | 39 |
| B: vision-language model | simulated photo (synthetic) | single page | 24.4 % [22.4, 26.3] (38 / 156) | 0.0 % [0.0, 0.0] (0 / 156) | 38 → 0 | 69.9 % → 23.3 % | 65.6 % → 53.9 % | 39 |
| B: vision-language model | simulated photo (synthetic) | all pages | 15.4 % [9.0, 23.1] (12 / 78) | 0.0 % [0.0, 0.0] (0 / 78) | 12 → 0 | 69.9 % → 23.3 % | 73.7 % → 62.0 % | 39 |
| B: vision-language model | real photo, full labels | single page | 20.0 % [0.0, 25.0] (2 / 10) | 0.0 % [0.0, 0.0] (0 / 10) | 2 → 0 | 60.0 % → 60.0 % | 70.4 % → 69.1 % | 3 |
| B: vision-language model | real photo, values only | single page | 33.3 % [25.0, 41.7] (4 / 12) | 0.0 % [0.0, 0.0] (0 / 12) | 4 → 0 | 33.3 % → 16.7 % | 56.7 % → 43.3 % | 3 |

Seen during design: these sets' failures are what this work answers. The single-page baseline reproduces the Step 3 rows exactly (checked by the run, which stops otherwise). Real photos are per page only.
<!-- END GENERATED: old_tests -->

## Failures

The worst 20 verified failures per pipeline on `test_v2`. Three kinds:

- **A comparison the verifier does not check** (A #1 and #2, the only dangerous ones).
  One layout F photo, "which of the item due dates comes first?". The table prints July
  23 for the first item and July 15 for the second; the model answered July 23. That date
  is printed, under "Must arrive by", with the role item deadline, so every check passes.
  The verifier confirms where a value came from, not that it is the earliest of several.
  In the all-pages letter page 2's answer (the hearing date) was rightly rejected, which
  left page 1's wrong one standing.
- **A cue that means something else on an unseen layout** (A #8, B #4, #7, #8, #11, #12,
  #20, office phone). On layouts E and G the language-line number is printed seven times
  in the taglines, each after "call"; the table reads "call" as the office phone. The real
  office phone has no cue the table knows and is rejected as role unknown. This is the
  limit the plan predicted, observed.
- **Requested documents** (most of the rest). The documents check only confirms that the
  answer's words are printed; it cannot tell the request list from other document words
  on the page, or a partial list from a complete one. Not a deadline, but a wrong list
  sends a person to gather the wrong papers.

<!-- BEGIN GENERATED: failures -->
#### A: OCR + text model

| # | layout | source | pages | question | outcome | status | label words | rejected first answers | crop |
|---|---|---|---|---|---|---|---|---|---|
| 1 | layout_f_staggered_table | simulated photo (synthetic) | all pages | earliest_item_deadline | wrong (dangerous) | answered | 'must arrive by' | role:hearing_request_deadline | ![ocr_llm_01_l_1d471f802a97.jpg](step7_assets/ocr_llm_01_l_1d471f802a97.jpg) |
| 2 | layout_f_staggered_table | simulated photo (synthetic) | single page | earliest_item_deadline | wrong (dangerous) | answered | 'must arrive by' | - | ![ocr_llm_02_q_44c6f257bad1.jpg](step7_assets/ocr_llm_02_q_44c6f257bad1.jpg) |
| 3 | layout_a_letter | simulated photo (synthetic) | all pages | premium | wrong | answered | 'monthly premium' | - | ![ocr_llm_03_l_07c290ddbea1.jpg](step7_assets/ocr_llm_03_l_07c290ddbea1.jpg) |
| 4 | layout_e_two_column | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_04_l_22111ac3dbbd.jpg](step7_assets/ocr_llm_04_l_22111ac3dbbd.jpg) |
| 5 | layout_c_prefilled_form | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_05_l_252d0b7fc16c.jpg](step7_assets/ocr_llm_05_l_252d0b7fc16c.jpg) |
| 6 | layout_d_action_table | clean | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_06_l_28528b084c0c.jpg](step7_assets/ocr_llm_06_l_28528b084c0c.jpg) |
| 7 | layout_d_action_table | clean | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_07_l_2a899cd8b5a9.jpg](step7_assets/ocr_llm_07_l_2a899cd8b5a9.jpg) |
| 8 | layout_g_three_page | simulated photo (synthetic) | all pages | office_phone | wrong | answered | 'call' | role:unknown | ![ocr_llm_08_l_4467b4a7ec69.jpg](step7_assets/ocr_llm_08_l_4467b4a7ec69.jpg) |
| 9 | layout_e_two_column | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_09_l_51f890815968.jpg](step7_assets/ocr_llm_09_l_51f890815968.jpg) |
| 10 | layout_c_prefilled_form | simulated photo (synthetic) | all pages | income_limit | wrong | answered | 'income limit' | - | ![ocr_llm_10_l_570d9ef2689a.jpg](step7_assets/ocr_llm_10_l_570d9ef2689a.jpg) |
| 11 | layout_c_prefilled_form | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_11_l_7918dd1a7113.jpg](step7_assets/ocr_llm_11_l_7918dd1a7113.jpg) |
| 12 | layout_f_staggered_table | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_12_l_7b0eb0ca9bff.jpg](step7_assets/ocr_llm_12_l_7b0eb0ca9bff.jpg) |
| 13 | layout_b_summary_box | simulated photo (synthetic) | all pages | income_limit | wrong | answered | 'income limit' | value:unreadable | ![ocr_llm_13_l_8210e8ff03c1.jpg](step7_assets/ocr_llm_13_l_8210e8ff03c1.jpg) |
| 14 | layout_b_summary_box | clean | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_14_l_82fd9193490b.jpg](step7_assets/ocr_llm_14_l_82fd9193490b.jpg) |
| 15 | layout_c_prefilled_form | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | documents:not_printed | ![ocr_llm_15_l_88b3a8e3ff78.jpg](step7_assets/ocr_llm_15_l_88b3a8e3ff78.jpg) |
| 16 | layout_b_summary_box | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_16_l_aab34d13a2b2.jpg](step7_assets/ocr_llm_16_l_aab34d13a2b2.jpg) |
| 17 | layout_a_letter | simulated photo (synthetic) | all pages | income_limit | wrong | answered | 'income limit' | - | ![ocr_llm_17_l_aaf57875cdbe.jpg](step7_assets/ocr_llm_17_l_aaf57875cdbe.jpg) |
| 18 | layout_e_two_column | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_18_l_bc66019a85a9.jpg](step7_assets/ocr_llm_18_l_bc66019a85a9.jpg) |
| 19 | layout_e_two_column | clean | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_19_l_d073c1d19ea4.jpg](step7_assets/ocr_llm_19_l_d073c1d19ea4.jpg) |
| 20 | layout_b_summary_box | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![ocr_llm_20_l_d58ded7a5c99.jpg](step7_assets/ocr_llm_20_l_d58ded7a5c99.jpg) |

#### B: vision-language model

| # | layout | source | pages | question | outcome | status | label words | rejected first answers | crop |
|---|---|---|---|---|---|---|---|---|---|
| 1 | layout_a_letter | clean | all pages | requested_documents | wrong | answered | - | - | ![vlm_01_l_05062da4f0d9.jpg](step7_assets/vlm_01_l_05062da4f0d9.jpg) |
| 2 | layout_e_two_column | clean | all pages | requested_documents | wrong | answered | - | - | ![vlm_02_l_13a877e6c463.jpg](step7_assets/vlm_02_l_13a877e6c463.jpg) |
| 3 | layout_b_summary_box | simulated photo (synthetic) | all pages | income_on_file | wrong | answered | 'monthly household income' | trace:not_printed | ![vlm_03_l_316350c71f63.jpg](step7_assets/vlm_03_l_316350c71f63.jpg) |
| 4 | layout_g_three_page | simulated photo (synthetic) | all pages | office_phone | wrong | answered | 'call' | role:unknown | ![vlm_04_l_4467b4a7ec69.jpg](step7_assets/vlm_04_l_4467b4a7ec69.jpg) |
| 5 | layout_c_prefilled_form | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![vlm_05_l_6d7d4c745b1c.jpg](step7_assets/vlm_05_l_6d7d4c745b1c.jpg) |
| 6 | layout_e_two_column | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![vlm_06_l_bc66019a85a9.jpg](step7_assets/vlm_06_l_bc66019a85a9.jpg) |
| 7 | layout_e_two_column | simulated photo (synthetic) | all pages | office_phone | wrong | answered | 'call' | role:unknown | ![vlm_07_l_e92c571cba03.jpg](step7_assets/vlm_07_l_e92c571cba03.jpg) |
| 8 | layout_e_two_column | simulated photo (synthetic) | all pages | office_phone | wrong | answered | 'call' | role:unknown | ![vlm_08_l_f8b5ae6eb0a1.jpg](step7_assets/vlm_08_l_f8b5ae6eb0a1.jpg) |
| 9 | layout_g_three_page | clean | single page | requested_documents | wrong | answered | - | - | ![vlm_09_q_237f77b3adfa.jpg](step7_assets/vlm_09_q_237f77b3adfa.jpg) |
| 10 | layout_c_prefilled_form | simulated photo (synthetic) | single page | requested_documents | wrong | answered | - | - | ![vlm_10_q_2cc4ca37a518.jpg](step7_assets/vlm_10_q_2cc4ca37a518.jpg) |
| 11 | layout_e_two_column | simulated photo (synthetic) | single page | office_phone | wrong | answered | 'call' | - | ![vlm_11_q_35c1e1d4d0c6.jpg](step7_assets/vlm_11_q_35c1e1d4d0c6.jpg) |
| 12 | layout_g_three_page | simulated photo (synthetic) | single page | office_phone | wrong | answered | 'call' | - | ![vlm_12_q_5bf6106882da.jpg](step7_assets/vlm_12_q_5bf6106882da.jpg) |
| 13 | layout_e_two_column | clean | single page | requested_documents | wrong | answered | - | - | ![vlm_13_q_6b56796d7b6b.jpg](step7_assets/vlm_13_q_6b56796d7b6b.jpg) |
| 14 | layout_e_two_column | simulated photo (synthetic) | single page | requested_documents | wrong | answered | - | - | ![vlm_14_q_8dce5604674b.jpg](step7_assets/vlm_14_q_8dce5604674b.jpg) |
| 15 | layout_a_letter | clean | single page | requested_documents | wrong | answered | - | - | ![vlm_15_q_a73f1a0efc9d.jpg](step7_assets/vlm_15_q_a73f1a0efc9d.jpg) |
| 16 | layout_b_summary_box | simulated photo (synthetic) | single page | income_on_file | wrong | answered | 'monthly household income' | trace:not_printed | ![vlm_16_q_b15dfbca3709.jpg](step7_assets/vlm_16_q_b15dfbca3709.jpg) |
| 17 | layout_g_three_page | simulated photo (synthetic) | single page | requested_documents | wrong | answered | - | - | ![vlm_17_q_d827b158a4a6.jpg](step7_assets/vlm_17_q_d827b158a4a6.jpg) |
| 18 | layout_g_three_page | simulated photo (synthetic) | single page | requested_documents | wrong | answered | - | - | ![vlm_18_q_3bbfbc3b1d44.jpg](step7_assets/vlm_18_q_3bbfbc3b1d44.jpg) |
| 19 | layout_e_two_column | simulated photo (synthetic) | all pages | requested_documents | wrong | answered | - | - | ![vlm_19_l_1e5c3a4a99e2.jpg](step7_assets/vlm_19_l_1e5c3a4a99e2.jpg) |
| 20 | layout_e_two_column | simulated photo (synthetic) | all pages | office_phone | wrong | answered | 'call' | role:unknown | ![vlm_20_l_38e48e62a68e.jpg](step7_assets/vlm_20_l_38e48e62a68e.jpg) |

The worst verified failures on test_v2 by the Step 3 ranking (dangerous first, then confidence), at most three per notice. A crop shows the page of the accepted answer with the supporting box in red; a failure with no accepted answer shows the first page that stated one.
<!-- END GENERATED: failures -->

## What the verifier cannot catch

- **A value misread the same way by the model and by OCR.** Pipeline A's answers come
  from the OCR text it is checked against, so an OCR misread that the model copies is
  printed "on the page" as far as the verifier knows. No such deadline was found on
  `test_v2`, but nothing in the design rules it out.
- **Label words that mean something else on an unseen layout.** Shown above with "call".
  A cue table written from five layouts carries their wording; a sixth agency's letter
  will have its own. Wrong roles were 13.5 % of values on layout E.
- **Questions about relations between values:** earliest, latest, sums. The verifier
  checks one value against its source.
- **Anything about the documents list beyond its words being printed.**
- **Real photos at scale.** The old sets hold 48 real-photo deadline questions per
  pipeline; `test_v2` has none (follow-up 34). Simulated photos are synthetic.

## Run time

The plan estimated about 7 h, from Step 3's 15 s (A) and 22 s (B) per page. Measured, on
the same laptop, 2026-12-28 22:07 to 2026-12-29 14:31 EST: **16 h 24 min.**

| step | wall time | of which: extraction | retry calls (main run) |
|---|---|---|---|
| A `test_v2` | 3 h 55 min | 2 h 21 min (560 pages, 15.1 s each) | 376, 2,019 s |
| A old test, unseen layout | 13 min, 46 min | cached | 72, 261 |
| B `test_v2` | 10 h 10 min | 5 h 10 min (560 pages, 33.2 s each) | 707, 5,072 s |
| B old test, unseen layout | 23 min, 56 min | cached | 162, 372 |

B's pages took 33 s against Step 3's 22 s, while A's matched Step 3 (15 s). The fanless
laptop ran B on a charger that did not keep up (battery 100 % → 41 % during the step), so
it probably throttled; this was not measured. B's ablation retries (250 oracle-roles
and 156 fallback calls) and verifier work explain part of the remaining 5 h; about 2.8 h
of it was not broken down further.

## Ledger

<!-- BEGIN GENERATED: ledger -->
| time | event | pipeline | split | seen during design | note |
|---|---|---|---|---|---|
| 2026-12-29T02:50:48+00:00 | test_data_contact | - | test_v2 |  | 2026-12-29 build checks before the test runs printed counts only: notices per layout (20 each, A-G), items per split, moved items 0, earlier questions unchanged 12181 of 12181, leakage counts 0, simulated set 280 images and 2672 questions. No page, value or answer was looked at. |
| 2026-12-29T03:07:15+00:00 | started | ocr_llm | test_v2 |  |  |
| 2026-12-29T07:02:40+00:00 | finished | ocr_llm | test_v2 |  | 560 extraction calls, 0 cached |
| 2026-12-29T07:02:43+00:00 | started | ocr_llm | test | yes |  |
| 2026-12-29T07:15:26+00:00 | finished | ocr_llm | test |  | 0 extraction calls, 155 cached |
| 2026-12-29T07:15:29+00:00 | started | ocr_llm | test_unseen_layout | yes |  |
| 2026-12-29T08:01:36+00:00 | finished | ocr_llm | test_unseen_layout |  | 0 extraction calls, 167 cached |
| 2026-12-29T08:01:39+00:00 | started | vlm | test_v2 |  |  |
| 2026-12-29T18:11:33+00:00 | finished | vlm | test_v2 |  | 560 extraction calls, 0 cached |
| 2026-12-29T18:11:43+00:00 | started | vlm | test | yes |  |
| 2026-12-29T18:35:10+00:00 | finished | vlm | test |  | 0 extraction calls, 155 cached |
| 2026-12-29T18:35:13+00:00 | started | vlm | test_unseen_layout | yes |  |
| 2026-12-29T19:31:31+00:00 | finished | vlm | test_unseen_layout |  | 0 extraction calls, 167 cached |
| 2026-12-30T22:42:09+00:00 | test_data_contact | - | test_v2 |  | 2026-12-30, after both test runs: categorized the missed deadline questions of both pipelines from stored records, measured how often each check rejected right and wrong candidates, re-traced rejected dates in the cached OCR text, and read the OCR lines of a few layout E and G pages. No model ran and nothing was rerun. test_v2 is design data for Step 7b from here on; its results stay as reported. |
<!-- END GENERATED: ledger -->
