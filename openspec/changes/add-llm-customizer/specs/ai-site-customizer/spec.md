## ADDED Requirements

### Requirement: LLM Interpretation with Closed Tool Contract
When the deterministic interpreter cannot understand an instruction, the agent SHALL interpret it through an LLM configured for tool calling, restricted to a closed catalog of tools (header color, header text, site texts, catalog item fields, menu add/remove, targeted file replacement and an explicit no-op). The agent SHALL execute only the returned tool call, validating its arguments against the tool's schema before applying it through the existing change pipeline. The agent SHALL NOT accept free-form generated HTML/CSS from the model, and the model SHALL NOT be granted any capability beyond the catalog.

#### Scenario: Instruction beyond the regex interpreter is applied
- **WHEN** the user gives an instruction the deterministic interpreter does not understand (e.g. "adicione uma entrada de contato no menu")
- **THEN** the LLM resolves it to a catalog tool call and the change is applied through the existing validation and re-render pipeline

#### Scenario: Model output outside the contract is rejected
- **WHEN** the model returns a tool call whose name is not in the catalog or whose arguments fail the tool schema
- **THEN** the call is rejected without any change to the site and the rejection is recorded

#### Scenario: Generated markup is never applied directly
- **WHEN** the model attempts to return raw HTML or CSS instead of a tool call
- **THEN** the agent rejects it and no file is modified

### Requirement: Deterministic-First Execution and Fallback
The agent SHALL always attempt the deterministic interpreter first, with no LLM involvement. The LLM path SHALL activate only when the deterministic interpreter fails to understand the instruction. When the LLM is disabled, unconfigured, over budget or unavailable after bounded retries, the agent SHALL fall back to the previous behavior (error response) and SHALL NOT fail in a way that differs from the pre-LLM system.

#### Scenario: Simple instructions never call the LLM
- **WHEN** the user issues an instruction supported by the deterministic interpreter (e.g. changing the header color to a hex value)
- **THEN** it is applied without any LLM call, cost or added latency

#### Scenario: Provider outage degrades gracefully
- **WHEN** the LLM provider is unreachable within the configured timeout and retries
- **THEN** the request fails with the same error shape as the pre-LLM system and the site is unchanged

#### Scenario: Kill switch restores legacy behavior
- **WHEN** `LLM_ENABLED` is set to false
- **THEN** no LLM call is ever made and only deterministic interpretation is attempted

### Requirement: Ambiguity Handled by Explicit No-Op
For instructions that are ambiguous, out of scope or unsafe to resolve, the LLM SHALL return an explicit no-op with an explanation instead of guessing; the agent SHALL surface that explanation and leave the site unchanged.

#### Scenario: Ambiguous instruction is not guessed
- **WHEN** the user issues an instruction that could target multiple different changes
- **THEN** the agent responds with the no-op explanation and applies nothing

### Requirement: Bounded Cost and Availability Guard
The system SHALL bound LLM usage: a per-call timeout, a bounded retry count, and a monthly usage budget; when the budget is exceeded the system SHALL automatically stop calling the LLM and continue in deterministic-only mode until the budget is reset.

#### Scenario: Budget exceeded disables the LLM path
- **WHEN** estimated monthly LLM spend reaches the configured budget
- **THEN** subsequent customizations run without LLM calls and remain functional

### Requirement: Minimum Data Exposure to the Provider
The agent SHALL send the model only a minimal site inventory (template, domain, configuration keys, menu, item ids and titles) required to resolve the instruction — not full site files or visitor data — and SHALL NOT write model prompts or responses to logs unless explicitly enabled for debugging.

#### Scenario: Prompt logging is off by default
- **WHEN** prompt logging is not explicitly enabled
- **THEN** no prompt or model response content appears in any log

#### Scenario: Inventory excludes bulk content
- **WHEN** a site has catalog items with long descriptions
- **THEN** the inventory sent to the model contains item ids and titles but not the full descriptions

### Requirement: Customization Decision Observability
For every customization attempt the system SHALL record a structured observation of: interpretation path used (deterministic, primary LLM, fallback LLM), tool name, success or error, latency, token counts and estimated cost, so that cost, accuracy and the most frequent no-op instructions can be audited.

#### Scenario: LLM usage is auditable
- **WHEN** a customization is resolved via the LLM
- **THEN** a record exists with the path, tool, outcome, latency, tokens and estimated cost

### Requirement: Evaluation Gate
The LLM interpretation path SHALL be validated against a versioned golden set of natural-language instructions with expected tool calls, covering supported, ambiguous and adversarial cases; the suite SHALL enforce a minimum correct-tool-call rate, a first-attempt schema-validity rate, and zero regressions on the deterministic corpus before changes to prompts, tools or models are released.

#### Scenario: Regressing the interpreter fails validation
- **WHEN** a prompt or tool change lowers the correct-tool-call rate below the gate on the golden set
- **THEN** validation fails and the change is not released
