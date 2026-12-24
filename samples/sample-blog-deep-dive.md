# [What Classic Machine Learning Finds in Your Eval Scores](https://www.langchain.com/blog/machine-learning-eval-scores)

Training lightweight gradient-boosted tree surrogate models on sampled agent eval verdicts lets engineering teams score 100% of production traces in milliseconds while exposing both harness failures and broken evaluators.

## Author & Context

Published on the LangChain Blog on December 23, 2026 by LangChain's applied ML group, this engineering write-up documents how the team analyzed production evaluation traces from [Chat LangChain](https://chat.langchain.com/), their documentation assistant. Because [LLM judges](https://docs.langchain.com/langsmith/llm-as-judge), decision models such as [Jev](https://www.langchain.com/blog/jev-agent-evals-langsmith), and [human annotation queues](https://docs.langchain.com/langsmith/annotation-queues) cost too much to run on every trace, teams normally evaluate a sample and collapse it into a single pass rate that hides why failures happen.

## Core Takeaways

- Converting unstructured agent traces into numeric execution features and text embeddings allows standard gradient-boosted trees to predict evaluator pass/fail verdicts without spending a single LLM call at inference time.
- Because a surrogate model learns to imitate the evaluator rather than ground-truth quality, inspecting it simultaneously diagnoses agent harness regressions and misaligned judges—exposing on Chat LangChain that empty errored runs passed the conciseness check while failing completeness.
- Three interpretability lenses—permutation-importance heatmaps, single-feature response curves, and per-trace SHAP plots—pinpointed that one-sixth of Chat LangChain traces errored with empty answers yet consumed more than half of all tokens.
- Surrogate patterns reveal associations rather than causal proofs; teams should promote failing traces into a golden regression dataset and validate one harness change at a time before deploying.

## Turning Traces and Eval Verdicts into Surrogate Models

An agent trace is an unstructured log of events that classical tabular models cannot ingest directly. LangChain starts by extracting a numeric feature row per trace without calling an LLM: operational counts capture what the agent did (tool calls, documents retrieved, conversation turns, errors), while output metrics record what it produced (token usage, runtime, question length, and answer length). For evaluators that assess semantic properties such as relevance, the pipeline appends embeddings of the question and answer.

Each scored trace provides a pass or fail label from an [online LLM evaluator](https://docs.langchain.com/langsmith/online-evaluations), a decision model, or a human annotation queue. While curated offline datasets can supply labels, LangChain finds randomly sampled production traces work better because they mirror live traffic and preserve real failure frequencies. One [gradient-boosted tree](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingClassifier.html) surrogate is trained per evaluator to output a fail score—the estimated probability that the evaluator will fail a given trace. Model quality is checked on held-out conversations never seen during training by verifying that the surrogate ranks genuine evaluator failures near the top far more accurately than random sampling.

## Three Views Inside a Surrogate Model

Once validated, engineers inspect the surrogate through three complementary diagnostic views to identify what passing and failing traces share.

A [permutation-importance](https://scikit-learn.org/stable/modules/permutation_importance.html) heatmap compares every evaluator side by side. Shuffling one feature across traces and measuring how much failure-ranking accuracy drops quantifies how strongly an evaluator depends on that feature, while directional arrows show whether passing or failing traces carry higher average values. On Chat LangChain, each evaluator leaned on distinct signals: answer completeness depended primarily on answer length, user satisfaction tracked whether the reply included a link, and task completion depended on a combination of features.

Single-feature response curves isolate one variable, such as answer length, to plot predicted pass probability as the value rises and identify where additional length or effort stops improving outcomes.

A [SHAP](https://shap.readthedocs.io/en/latest/) plot zooms into a single evaluator with every trace plotted as a colored dot across features ranked by importance. On Chat LangChain's answer completeness plot, high agent-step counts clustered on the negative side, showing that long multi-step loops correlated with failing answers. On the answer-length row, low-value dots sat roughly 50 percentage points below baseline; inspecting them revealed empty answers from traces that terminated in an error. Those errored runs represented one-sixth of all traces yet accounted for over half of total token spend.

## Separating Agent Bugs from Evaluator Misalignment

Because the surrogate copies whatever the evaluator rewards or penalizes, any strong feature relationship can point to the agent, the evaluator, or both. On Chat LangChain, three concrete patterns pointed straight at evaluator alignment issues. First, task completion failed nearly three-quarters of requests answered without search versus roughly one-third when search ran, largely because non-search turns were greetings, test messages, or off-topic prompts whose grading rules had never been defined. Second, the conciseness evaluator passed almost every trace that errored out with no answer while answer completeness failed nearly all of them, simply because an empty string looks maximally concise. Third, the correlation between links and user satisfaction left open whether links actually helped users or merely triggered judge bias—a distinction only an A/B run with and without links can settle.

## Controlled Regression Testing and Full-Traffic Scoring

LangChain cautions that every surrogate finding is observational rather than causal: hard user questions can simultaneously trigger long agent loops and incomplete answers, so capping loop count might fail to fix the root issue. The recommended engineering workflow collects the traces behind each finding into a [golden regression dataset](https://www.langchain.com/blog/how-we-build-evals-for-deep-agents), alters one variable at a time, evaluates the candidate version offline against the fixed set, and compares live evaluator pass rates after rollout.

In production, the [reference quickstart script](https://github.com/langchain-samples/evaluator-surrogates-quickstart) requires `langsmith` `0.14.14` or later, `scikit-learn`, and `numpy`, treating scores below `0.5` as failures. Once a project accumulates a few hundred scored traces—whether via online evaluators or sampled annotation queues—training one surrogate per evaluator takes seconds and scores every skipped trace in milliseconds, turning sparse evaluation samples into full-traffic failure triage.
