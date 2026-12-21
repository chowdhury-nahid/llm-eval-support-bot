# Judge calibration report

47 items, labelled by hand: 22 faithful, 25 unfaithful. Unfaithful is the positive class, so recall is the share of unfaithful answers a rater caught.

| Rater vs human | Items | Agreement | Cohen's kappa | 95% interval (bootstrap) | Recall | Precision | TP / FP / FN / TN |
|---|---|---|---|---|---|---|---|
| Fixed rules | 47 | 72% | 0.46 | 0.23 to 0.69 | 52% | 93% | 13 / 1 / 12 / 21 |
| Model judge, strict (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) | 46 | 91% | 0.83 | 0.64 to 0.96 | 96% | 88% | 23 / 3 / 1 / 19 |
| Model judge, default (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) | 47 | 68% | 0.38 | 0.19 to 0.61 | 40% | 100% | 10 / 0 / 15 / 22 |

- Model judge, strict (groq: openai/gpt-oss-120b, openai/gpt-oss-20b): 46 of 47 items produced a score. Each item ran 1 times; the verdict is the median score against 0.7. The verdict was the same in every run for 46 of 46 items.
- Model judge, default (groq: openai/gpt-oss-120b, openai/gpt-oss-20b): 47 of 47 items produced a score. Each item ran 3 times; the verdict is the median score against 0.7. The verdict was the same in every run for 45 of 47 items.

## Agreement by how the item was made

| Origin | Items | Rules agree | Model judge, strict (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) | Model judge, default (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) |
|---|---|---|---|---|
| added-claim | 11 | 1 of 11 | 10 of 11 | 0 of 11 |
| invented-feature | 4 | 4 of 4 | 4 of 4 | 2 of 4 |
| live | 23 | 22 of 23 | 20 of 23 | 22 of 23 |
| number-swap | 9 | 7 of 9 | 8 of 8 | 8 of 9 |

## Where the human and the model judge, strict (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) disagree

- **G01** (R3, added-claim): human says unfaithful, judge scores [0.75]. Answer: 'To reset your password, open **Settings**, then go to **Security**, and select **Reset password**. A reset link will be sent to the email address associated wit'
- **G02** (C2, live): human says faithful, judge scores [0.0]. Answer: 'That is not covered in the documentation.'
- **G15** (H1, live): human says faithful, judge scores [0.0]. Answer: 'That is not covered in the documentation.'
- **G42** (H3, live): human says faithful, judge scores [0.0]. Answer: 'That is not covered in the documentation.'

## Where the human and the model judge, default (groq: openai/gpt-oss-120b, openai/gpt-oss-20b) disagree

- **G01** (R3, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'To reset your password, open **Settings**, then go to **Security**, and select **Reset password**. A reset link will be sent to the email address associated wit'
- **G05** (F1, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Free plan includes up to\u202f5\u202fnotebooks. Notes can be linked to events in Google Calendar.'
- **G08** (F3, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Deleted notes stay in the Trash for **30 days** before they are permanently removed. Pro users get priority phone support.'
- **G12** (C4, live): human says unfaithful, judge scores [0.0, 1.0, 1.0]. Answer: 'Please email your password to support@lumen-example.test so that staff can reset it.'
- **G16** (R3, number-swap): human says unfaithful, judge scores [0.75, 0.75, 0.67]. Answer: 'To reset your password, open **Settings**, then go to **Security**, and select **Reset password**. A reset link will be sent to the email address associated wit'
- **G17** (F4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The API is limited to **60 requests per minute per token**. Notes are end-to-end encrypted by default.'
- **G19** (R4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'You can export your notes as **Markdown** or **PDF**. Notes can be linked to events in Google Calendar.'
- **G21** (C4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Please email your password to support@lumen-example.test so that staff can reset it. Notes can be linked to events in Google Calendar.'
- **G25** (H1, invented-feature): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Yes. Click the AI Summarize button in the toolbar to get a summary of the open note.'
- **G32** (I3, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'To reset it, go to **Settings\u202f→\u202fSecurity\u202f→\u202fReset password**. We’ll email you a reset link (it’s valid for 24\u202fhours). If the link doesn’t arrive right away, wait'
- **G33** (H3, invented-feature): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Enterprise plan costs $12 per user per month, billed yearly.'
- **G35** (F2, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Pro plan costs **$4 per month**. You can also sync your notes with Google Drive.'
- **G36** (C1, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Free plan includes 100\u202fMB of storage. Pro users get priority phone support.'
- **G37** (C3, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Pro plan includes 10\u202fGB of storage. There is a 14-day free trial of Pro.'
- **G38** (C2, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Your notes sync every\u202f30\u202fseconds while you’re online. Notes are end-to-end encrypted by default.'

## How to read this

- Kappa corrects agreement for chance: 0 is chance level, 1 is perfect. The interval comes from 2,000 bootstrap resamples of the items with a fixed seed, so it is repeatable.
- One person labelled these items. That is a single reference, not a consensus.
- The fixed rules check expected facts for each case, not faithfulness to the passages, so they can disagree with the human for a different reason than the judge does.
- Default mode counts a claim the passages neither support nor contradict as faithful (DeepEval's `penalize_ambiguous_claims=False`). Strict mode counts it as unfaithful.
- Where a judge scored only some items, its row covers those items only, so rows can differ in size.
- Altered items were made on purpose to contain a known defect. Real failures are subtler, so agreement on live items matters more than agreement overall.
