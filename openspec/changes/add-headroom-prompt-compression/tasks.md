## 1. Measure first

- [ ] 1.1 Tool `tests/measure_prompt_tokens.py`: tokens per part (system, tools, instruction, inventory) for sites with 3, 50 and 200 items, using the provider tokenizer when a key exists and a conservative estimate otherwise
- [ ] 1.2 Summarize `tokens_in` from the real usage log by day and record the share attributable to the inventory
- [ ] 1.3 Record the decision: the minimum inventory size worth compressing, and the saving that would justify enabling

## 2. Compression module

- [ ] 2.1 `prompt_compression.py`: flag, threshold, time limit, lazy import of `headroom` after the offline and telemetry variables are set
- [ ] 2.2 Exactness guard (ids, hrefs, text keys, file names, instruction) and fallback on error, timeout or missing package
- [ ] 2.3 `requirements-headroom.txt` with the pinned base package; nothing added to the default requirements

## 3. Adapter and logging

- [ ] 3.1 Apply compression to the inventory part in `_user_content`, leaving the system prompt, tools and instruction untouched
- [ ] 3.2 Usage log fields: `compression` (off, applied, skipped_small, fallback), `tokens_saved_estimate` and `fallback_reason`; no content
- [ ] 3.3 Cost accounting keeps using the tokens the provider reports

## 4. Tests

- [ ] 4.1 Off by default: the request is identical to today's
- [ ] 4.2 Small inventory is untouched; large inventory is compressed and the instruction is verbatim
- [ ] 4.3 Adversarial inventory (similar ids, hrefs with query strings, unicode titles): guard accepts only exact survival
- [ ] 4.4 Compressor error, timeout and missing package fall back without raising
- [ ] 4.5 No network during compression and the vendor switches are set before import (offline test with sockets disabled)

## 5. Evaluation and rollout

- [ ] 5.1 `run_eval.py --mode live --compress` and the comparison report: tool accuracy, schema validity, tokens in, with and without
- [ ] 5.2 Acceptance rule written into the report: no accuracy loss and a minimum saving on catalogs of 50 or more items, else the option stays off
- [ ] 5.3 Install on the production Python and import it; `verify` warns when `LLM_COMPRESSION=headroom` but the package is missing, unpinned or the offline switches are absent

## 6. Docs

- [ ] 6.1 `LLM_SETUP.md` and `.env.example`: variables, measurement results, privacy statement (nothing new leaves the machine; vendor telemetry disabled) and rollback
- [ ] 6.2 Note in the privacy documentation that no new processor is involved
