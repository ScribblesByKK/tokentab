# Pricing and accuracy

## What the dollar figures are

Tokentab shows **API-equivalent cost**: the tokens your agents used, multiplied by the published per-token API price of the
model. It is what the same usage would have cost on pay-as-you-go. It is not what you were charged.

- On a **subscription** (Claude Pro or Max, ChatGPT Plus or Pro, Copilot, Google AI Pro) you pay a flat fee, so the
  API-equivalent figure measures how much value the plan gave you. Tokentab compares the two in **Plan Value**.
- On **pay-as-you-go** (an API key in OpenCode, for example) the figure is close to your real bill.

Set each agent's billing and monthly fee under **Plans** (or in `config.json`). The page then shows:

| Card | Meaning |
|---|---|
| API-Equivalent | Priced token usage in the selected range, with the change against the previous period. |
| Plan Value | API-equivalent cost minus what you actually paid: subscription fees prorated by day (monthly fee ÷ 30 × days in range) plus pay-as-you-go spend. Shown as "saved" or "over", and as a multiple (ROI). |
| Month Projection | Where this month is heading. The Outcomes tab shows it as a P25 / P50 / P75 band of your own daily pace (or a straight line) with last month for comparison. |
| Tokens & Cache | Total tokens, output tokens, and the share of prompt tokens served from cache. |
| Cache saved | An estimate of what prompt caching saved: cache-read tokens at about $2.70 per million (a $3 input price with a 90% discount). A rough guide, not a price list. |

## Where prices come from

Per-token prices come from [ccusage](https://github.com/ryoppippi/ccusage) (version 20.1.4, pinned), which uses the LiteLLM
price table. Tokentab does not fetch prices itself. Pinning means a price change appears when you upgrade Tokentab,
not silently.

## When a price is missing

A new or local model may not be in the table. Its tokens are still counted, its cost is excluded, and the page shows an
**unpriced** badge and a banner naming the model and how many tokens it used. Open **Plans & Pricing** and enter rates in
dollars per million tokens (input, output, cache read, cache write). They are saved to `data/overrides.json`, which the collector reads on every
sync, so the badge goes away once a sync has run. Or put them in `config.json`:

```json
{ "customPricing": { "models": { "my-local-model": { "input": 0.2, "output": 0.8, "cacheRead": 0.02, "cacheWrite": 0.25 } } } }
```

A custom rate is only used for models ccusage cannot price; it never overrides a published price. Matching tolerates
prefixes, so a rate for `qwen3-coder` also prices `qwen3-coder:30b`.

## Where the numbers can be wrong

- **Tokens are exact; dollars are an estimate.** Token counts come straight from the logs. Prices can differ from your
  contract (enterprise discounts, priority tiers, regional pricing) and the long-context and batch tiers are only
  as detailed as the price table.
- **Duplicate messages.** The same assistant message can be written to more than one log (resumed or forked sessions).
  Tokentab counts each message id once, the same way ccusage does. Logs that have disappeared from disk do not count.
- **History is only as long as the agent keeps it** on the machine that runs Tokentab, and only as long as you have synced
  for the others. See [How it works](how-it-works.md#what-is-kept).
- **Subscriptions that bill by usage** (extra usage credits, overage) are not separated from the flat fee.
- **Time zones.** Days and the busiest-hours grid use the timezone shown in the header (set `TZ` in Docker).

If a total looks wrong, compare one agent and one day with `ccusage daily` run directly on that machine. They should agree.
