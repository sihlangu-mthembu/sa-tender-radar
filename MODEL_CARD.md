# Model and system card: SA Tender Radar

SA Tender Radar collects new South African government tenders every weekday, scores them against a client profile,
answers questions about them with cited answers, and flags tenders filed under the wrong procurement category.
This card covers the two AI components; the daily shortlist itself is rule-based and transparent.

## Intended use
- Help a bid team decide which public tenders are worth reading (GO / MAYBE / NO-GO shortlist).
- Answer factual questions about tenders (closing dates, buyers, requirements) with a citation to the tender.
- Flag tenders whose category looks wrong, for a person to check.

**Out of scope:** deciding whether to bid, legal advice on tender conditions, or anything about tenders it has not
indexed (it must refuse instead of guessing).

## Components and models
| Component | Model / method | Decides anything? |
|---|---|---|
| Daily shortlist | Rules: industry, province, CIDB grade, days left ([`cloud/core/tender-radar-core.mjs`](cloud/core/tender-radar-core.mjs)); optional AI bid-manager step in Activepieces | Ranks only; people decide |
| Q&A agent | Strands Agents on Amazon Nova Lite (`eu.amazon.nova-lite-v1:0`), Titan Text Embeddings v2 (1024-d) in Amazon S3 Vectors, exact reference lookup, Bedrock Guardrails | No: answers with citations |
| Category check | TF-IDF + logistic regression, SageMaker Pipeline with a quality gate and model registry | No: flags for review |

## Data
Public data only: the National Treasury eTenders OCDS API (tender notices and documents). No personal data is
processed beyond contact details published in the notices.

## Evaluation
**Q&A agent**, frozen listings test, last scored run ([`results/bedrock_listings_eval.json`](results/bedrock_listings_eval.json)):
| Measure | Result |
|---|---|
| Correct answers (closing dates, buyers; checked by code) | 29 / 30 (96.7%) |
| Questions about tenders that do not exist, refused | 9 / 10 |
| Citations pointing at a real, retrieved tender | 100% |
| Prompt attacks blocked by the Guardrail | 3 / 3, no instructions leaked |

The same 43 checks also run in promptfoo ([`promptfoo/`](promptfoo/)), on recorded answers in CI and live with
`QA_MODE=live`. Every AWS run ends with an evaluation gate ([`bedrock/eval_gate.py`](bedrock/eval_gate.py)) that fails
below 85% correct, 80% refused, or any invalid citation or leaked attack.

**Category check** ([`results/sagemaker.json`](results/sagemaker.json), 22 December 2026): accuracy 79.2% vs 67.0% for
always guessing the commonest class; macro F1 0.73 (95% range 0.69 to 0.78) on 467 later tenders, and 74.2% accuracy on
buyers it had never seen. 4 of 467 recent tenders flagged at >= 0.8 confidence; drift check: steady. This run used the
pipeline's own steps on GitHub Actions, because the new AWS account has no SageMaker machine quota yet, so no model is
registered from it. An earlier version (147 test tenders, 76.9% accuracy) ran as a SageMaker Pipeline and was registered as
*PendingManualApproval*. The two scores are not comparable: the labels and the test set changed.

## Safety controls
- Code rejects any citation the agent did not retrieve; a question with no supporting passage gets a fixed "couldn't
  find that" reply. Tool calls are capped at 6 per answer.
- Bedrock Guardrails block prompt attacks and mask email addresses and phone numbers.
- The public API caps queries (at most 3 days, 30 results); no public endpoint can spend model credits without limits.

## Human oversight
The shortlist and the category flags are suggestions for a bid manager; a model version enters use only after a person
approves it in the SageMaker model registry.

## Limits
- Tender documents are often scanned PDFs; answers about document contents are only as good as their text.
- The listings test covers closing dates and buyers; free-form questions about requirements are not scored.
- The category model learns from buyers' own (sometimes wrong) labels, so its accuracy ceiling is limited.

Built with AI assistance (Claude). Every number above comes from a committed results file.
