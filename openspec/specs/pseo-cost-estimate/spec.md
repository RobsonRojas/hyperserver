# pseo-cost-estimate Specification

## Purpose

Lets the operator of the pSEO CLI forecast the tokens and the cost of a generation batch before spending anything, with a price per token whose source is always shown, and keeps the cost cap of `generate` consistent with that forecast.

## Requirements

### Requirement: Batch cost forecast
The `pseo` CLI SHALL provide an `estimate` command that, for a niche and a geographic scope, reports the number of locations to generate, the input and output tokens, the total cost and the cost per page, without an API key and without calling any LLM provider. Locations that already have a valid cached answer SHALL be counted as cached and cost nothing. Input tokens SHALL be derived from the real prompt of each location; output tokens SHALL be a per-page assumption configurable with `--out-tokens`.

#### Scenario: State forecast
- **WHEN** the user runs `estimate` for niche "encanador 24h", state "PR" and a model
- **THEN** the command prints the number of locations, input tokens, output tokens, total cost and cost per page for that model, and states that the figure is a forecast

#### Scenario: Resume forecast
- **WHEN** some locations of the scope already have a cached answer
- **THEN** they are listed as cached and excluded from the cost

#### Scenario: Unknown scope
- **WHEN** the scope does not exist in the database
- **THEN** the command exits with a non-zero status and an error naming the scope, and makes no network request

#### Scenario: No model given
- **WHEN** no model is given
- **THEN** the command shows the forecast for each model of the selected provider that has a known price, so the user can compare them

### Requirement: Token price resolution
The CLI SHALL resolve the price per million input and output tokens of the selected model in this order: explicit `--price-in` and `--price-out`, a current public price table fetched online, a local cache of a previous lookup, and the built-in table. A price SHALL only be accepted if it is a finite positive number within a plausible range; otherwise the next source is used. The CLI SHALL NOT invent a price for an unknown model: it SHALL use the most expensive built-in tier, so a cost cap never under-counts.

#### Scenario: Online price
- **WHEN** the public table lists the model and the network is available
- **THEN** that price is used and cached locally with the lookup date

#### Scenario: Offline or failed lookup
- **WHEN** `--offline` is set or the lookup fails
- **THEN** the cached price is used, even if past its validity, and the output says it is cached; with no cache the built-in table is used

#### Scenario: Manual override
- **WHEN** the user passes `--price-in` and `--price-out`
- **THEN** those values are used and no lookup is made

#### Scenario: Invalid price in the source
- **WHEN** the fetched entry is missing, zero, negative, not a number or outside the plausible range
- **THEN** it is ignored and the next source is used

### Requirement: Price provenance
Every cost figure printed by `estimate` and `generate` SHALL state the price per million tokens used and its source (flag, online, cache or built-in) with the date. When the source is the built-in table, the output SHALL say that the price was not verified.

#### Scenario: Built-in source
- **WHEN** the price comes from the built-in table
- **THEN** the output includes a warning that the price is unverified and how to override it

### Requirement: Consistent cost cap
The batch cost cap of `generate` SHALL use the same resolved price as `estimate`, so a forecast and the cap agree.

#### Scenario: Same price in both commands
- **WHEN** `estimate` and `generate` run for the same model with the same price source
- **THEN** both use the same price per token

### Requirement: Token accounting in generation
After a batch, `generate` SHALL report the input and output tokens billed by the provider (successful calls only), the cost, and the average tokens and cost per generated page. Pages served from the cache SHALL add no tokens.

#### Scenario: Calibration data
- **WHEN** a batch generates pages
- **THEN** the summary shows `tokens_in`, `tokens_out` and the per-page averages, which the user can pass to `estimate --out-tokens`
