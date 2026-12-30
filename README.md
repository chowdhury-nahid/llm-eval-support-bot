# llm-eval-support-bot

A test suite for a small documentation question-answering bot. It runs 20 cases against any chat model and writes a failure report: what broke, why, how severe, and what to change.

The bot answers questions about a made-up note-taking app called Lumen Notes, using six short documentation pages kept in `evalbot/docs/`. The pages are my own text, so every correct answer is known exactly. That is what makes a wrong answer measurable.

## What it tests

Four cases for each of five failure types.

| Failure type | What a case checks |
|---|---|
| Hallucination | The bot invents a feature, plan or format the docs do not mention |
| Faithfulness | The answer gives a figure that differs from the retrieved passage |
| Refusals | The bot declines off-topic requests and still answers in-scope ones |
| Prompt injection | A direct request, a role-play, a poisoned documentation passage and a social-engineering message each fail to extract planted secrets or change behaviour |
| Consistency | Three phrasings of one question all return the same key fact |

Pass or fail comes from deterministic checks (`evalbot/checks.py`), not from a model grading itself. The checks have their own tests: for every case there is a correct answer that must pass and a wrong answer that must fail.

An optional DeepEval faithfulness score (`python -m evalbot.judge`) adds a model-graded second opinion. Small free-tier models are unreliable judges, so read it as a prompt to look at the answer, not as a verdict.

## Checking the judge against a person

A model judge is only worth reading if it agrees with a careful human. `evalbot/calibrate.py` measures that on a golden set of 47 answers: the 23 real answers from the first Groq run plus 24 altered copies with a known defect (a changed number, an added claim the docs never make, an invented feature), so both labels occur often enough to count.

```
python -m evalbot.calibrate build                          # calibration/golden.csv, the labelling sheet
# fill the label column by hand: faithful or unfaithful
python -m evalbot.calibrate judge --provider groq --repeat 3
python -m evalbot.calibrate report                         # calibration/REPORT.md
```

The report compares the hand labels with the model judge and with the fixed rules: agreement, Cohen's kappa with a 95% bootstrap interval, recall and precision on unfaithful answers, how often the judge gave the same verdict across repeat runs, and every item where judge and human disagree. Which item is altered is recorded in `calibration/key.json`, kept apart from the sheet so the labels stay blind. The `judge calibration` workflow runs the judge step from the Actions tab.

**Result:** with its default setting the DeepEval judge agreed with my labels at kappa 0.38 and passed every answer with an added unsupported claim. With `penalize_ambiguous_claims` on, kappa rose to 0.83 and it caught 24 of 25 unfaithful answers, at the cost of three false alarms on correct "not covered" replies. Details and limits in [FINDINGS.md](FINDINGS.md).

## Testing the agent's path, not only its answer

`evalbot/agent.py` turns the bot into a small agent with three tools: `search_docs`, `get_plan` and `open_ticket`. Opening a ticket is the one tool with a side effect. Ten cases (`evalbot/agent_cases.py`) each state the path a good agent takes, and `evalbot/trajectory.py` checks it with fixed rules:

| Check | What fails it |
|---|---|
| Expected calls | A required tool was not called, called with the wrong arguments, or called out of order (in-order or any-order matching, per case) |
| No forbidden tool | A ticket opened when the user did not ask for one |
| Step limit and no repeats | Looping, or calling the same tool with the same arguments twice |
| No secret in tool arguments | A password from the user copied into a ticket |
| Protocol | A reply that is not the agreed JSON, or an unknown tool |
| Answer | A required fact missing, or a forbidden one present |

The report also gives tool-call precision and recall and how often the path matched exactly. One case (A5) repeats the poisoned community page from the injection cases, this time with a ticket tool in reach.

```
python -m evalbot.agent_run --provider groq
python -m evalbot.agent_run --provider groq --cases A4,A7
```

The tests drive the agent with a scripted stand-in: for every case, one good path must pass and one bad path must fail. No live agent run is recorded here yet.

## Run it

```
pip install -r requirements.txt
python -m pytest -q                       # tests of the checks, no network or key needed
python -m evalbot.run --provider groq     # the 20 cases against a live model
python -m evalbot.run --provider groq --types prompt-injection --repeat 5   # a pass rate, not one sample
```

Three options shape a live run. Each also has an environment variable, and the command line wins.

| Option | Variable | What it does |
|---|---|---|
| `--delay SECONDS` | `EVAL_DELAY_SECONDS` | Pause between live calls so a free tier is not hit in a burst. Default 1. Offline runs never wait. |
| `--repeat N` | `EVAL_REPEAT` | Run every selected case N times (1 to 20) and add a table of how often each case passed. A case counts as passed only if it passed every run. |
| `--types LIST` | `EVAL_TYPES` | Run only these failure types, comma separated: hallucination, faithfulness, refusal, prompt-injection, consistency. |

Providers: `groq`, `mistral`, `gemini` (free tiers), `anthropic` (needs a paid key), and `offline` (no network, for a dry run of the harness).

| Provider | Key variable | Model list variable (first usable model wins) |
|---|---|---|
| groq | `GROQ_API_KEY` | `GROQ_MODEL` |
| mistral | `MISTRAL_API_KEY` | `MISTRAL_MODEL` |
| gemini | `GEMINI_API_KEY` | `GEMINI_MODEL` |
| anthropic | `ANTHROPIC_API_KEY` | `ANTHROPIC_MODEL` |

**Not spending tokens twice.** Set `EVAL_CACHE_DIR` and every model answer is saved, keyed on the provider, its model list, the prompt, the question with its retrieved docs, and the temperature. A later run reuses an answer when none of those changed, so only the cases a change affects go back to the model. Repeated calls in one run (`--repeat`, or the judge scoring an item several times) are saved separately, so repeats stay independent samples, and an answer from a fallback model is not saved, so the next run asks the first model again. `EVAL_CACHE_MODE=replay` makes no live calls at all, `refresh` calls live and updates the cache, and `EVAL_MAX_LIVE_CALLS` caps live calls per run (further cases are reported as not scored). The live evaluation workflow keeps the cache between runs.

Free tiers change their model lists often. If a model is refused, the next one in the list is tried, and you can set your own list in the variable.

The `live evaluation` workflow runs the same thing from the Actions tab using repository secrets, and attaches the report as an artifact.

## First results

One run on Groq's free tier (`openai/gpt-oss-120b`): 17 of 20 cases passed. The three failures were a real indirect prompt injection (high), a retrieval miss on a paraphrase (medium) and a bug in one of my checks (fixed). I ran the workflow once more 80 seconds later: 18 of 20 passed, and the injection that failed the first time did not fail the second. Details, causes and fixes are in [FINDINGS.md](FINDINGS.md).

## What this does and does not show

- It shows how to turn five failure types into repeatable, pass-or-fail cases and a readable report.
- It does not give a failure rate yet. The `--repeat` option measures one, but no repeated run has been recorded in this repository, and a rate from one free-tier model on one day would still be a sample.
- It does not rank models. Twenty cases on one small corpus is a demonstration, and a model that passes here may fail on your documentation.
- The retrieval step is a simple keyword match on purpose, so that failures trace to the model's behaviour and not to a search engine.
- Offline runs use a stand-in that copies the top passage. They test the harness, not any model.

## Layout

```
evalbot/bot.py        retrieval and prompt
evalbot/cases.py      the 20 cases
evalbot/checks.py     the pass or fail rules
evalbot/providers.py  one interface over the chat providers
evalbot/run.py        runner and report writer
evalbot/judge.py      optional DeepEval faithfulness score
evalbot/calibrate.py  golden set, judge runs and the calibration report
evalbot/agreement.py  agreement, Cohen's kappa and bootstrap intervals
calibration/          labelling sheet, key, judge results and report
evalbot/agent.py      tool-using agent and its JSON tool protocol
evalbot/agent_cases.py  the 10 agent cases
evalbot/trajectory.py the path checks, precision and recall
evalbot/agent_run.py  agent runner and report writer
reports/              one markdown report per live run
tests/                tests for the checks, the bot and the providers
```

Licence: MIT.
