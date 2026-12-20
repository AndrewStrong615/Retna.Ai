"""Pipeline evaluation: synthetic visit AUDIO -> Whisper transcript -> clinical extraction -> downstream review.

An extension of the conversation benchmark in this folder (ambient_eval/): the same reference format, the same
frozen scorer (ambient_eval.scoring, version pinned there), plus what that benchmark cannot see: speech recognition,
the production ambient service end to end, controlled error injection into the review stage, omission importance,
warning targeting, review burden, latency, tokens, cost and failures (docs/PIPELINE.md).

Nothing here changes the frozen benchmark: its data, scoring sources, pins and proposed baselines are untouched.
Bump PIPELINE_DATASET_VERSION when a pipeline case changes and PIPELINE_METRICS_VERSION when a pipeline metric changes.
"""
PIPELINE_DATASET_VERSION = "1.0.0"
PIPELINE_METRICS_VERSION = "1.0.0"
RUN_FORMAT = "pipeline-run/1"

# Anthropic first-party list prices, USD per million tokens (checked 2026-12-20; re-check before a paid run, see
# docs/PIPELINE.md). Cache reads are cheaper; the cost cap never relies on cache discounts.
PRICES_PER_MTOK = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cache_read": 0.20, "cache_write": 2.50},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}
HARD_COST_CEILING_USD = 50.0   # --max-cost-usd above this is refused outright
