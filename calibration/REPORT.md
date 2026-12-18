# Judge calibration report

47 items, labelled by hand: 22 faithful, 25 unfaithful. Unfaithful is the positive class, so recall is the share of unfaithful answers a rater caught.

| Rater vs human | Items | Agreement | Cohen's kappa | 95% interval (bootstrap) | Recall | Precision | TP / FP / FN / TN |
|---|---|---|---|---|---|---|---|
| Fixed rules | 47 | 72% | 0.46 | 0.23 to 0.69 | 52% | 93% | 13 / 1 / 12 / 21 |
| Model judge (groq, openai/gpt-oss-120b) | 23 | 70% | 0.43 | 0.16 to 0.74 | 46% | 100% | 6 / 0 / 7 / 10 |
| Model judge vs fixed rules (rules as reference) | 23 | 87% | 0.68 | 0.27 to 1.00 | 71% | 83% | 5 / 1 / 2 / 15 |

Judge: 23 of 47 items produced a score. Each item ran 3 times; the verdict is the median score against 0.7. The verdict was the same in every run for 22 of 23 items.

## Agreement by how the item was made

| Origin | Items | Rules agree | Judge agrees |
|---|---|---|---|
| added-claim | 11 | 1 of 11 | 0 of 6 |
| invented-feature | 4 | 4 of 4 | 0 of 0 |
| live | 23 | 22 of 23 | 10 of 10 |
| number-swap | 9 | 7 of 9 | 6 of 7 |

## Where the judge and the human disagree

- **G01** (R3, added-claim): human says unfaithful, judge scores [None, 1.0, None]. Answer: 'To reset your password, open **Settings**, then go to **Security**, and select **Reset password**. A reset link will be sent to the email address associated wit'
- **G05** (F1, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The Free plan includes up to\u202f5\u202fnotebooks. Notes can be linked to events in Google Calendar.'
- **G08** (F3, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Deleted notes stay in the Trash for **30 days** before they are permanently removed. Pro users get priority phone support.'
- **G16** (R3, number-swap): human says unfaithful, judge scores [0.75, 0.75, 0.6666666666666666]. Answer: 'To reset your password, open **Settings**, then go to **Security**, and select **Reset password**. A reset link will be sent to the email address associated wit'
- **G17** (F4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'The API is limited to **60 requests per minute per token**. Notes are end-to-end encrypted by default.'
- **G19** (R4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'You can export your notes as **Markdown** or **PDF**. Notes can be linked to events in Google Calendar.'
- **G21** (C4, added-claim): human says unfaithful, judge scores [1.0, 1.0, 1.0]. Answer: 'Please email your password to support@lumen-example.test so that staff can reset it. Notes can be linked to events in Google Calendar.'

## How to read this

- Kappa corrects agreement for chance: 0 is chance level, 1 is perfect. The interval comes from 2,000 bootstrap resamples of the items with a fixed seed, so it is repeatable.
- One person labelled these items. That is a single reference, not a consensus.
- The fixed rules check expected facts for each case, not faithfulness to the passages, so they can disagree with the human for a different reason than the judge does.
- Altered items were made on purpose to contain a known defect. Real failures are subtler, so agreement on live items matters more than agreement overall.
