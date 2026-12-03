## ADDED Requirements

### Requirement: Locate the Target Text in Large Files
When the AI agent edits an uploaded static site, the system SHALL find the part of each file relevant to the instruction before calling the model, regardless of where it sits in the file, and SHALL send the model that part of the original source instead of only the beginning of the file. The amount of file content sent per instruction SHALL be bounded by a fixed budget that does not grow with the size of the site.

#### Scenario: Text far from the start of a large page
- **WHEN** the owner asks to change text that sits beyond the first 12,000 characters of a large HTML file
- **THEN** the model receives the surrounding source of that text and the edit is applied to it

#### Scenario: Instruction names the text in quotes
- **WHEN** the instruction quotes a phrase
- **THEN** the occurrences of that phrase are located first, ignoring case and accents

#### Scenario: Script and style bodies are not sent as page text
- **WHEN** the system builds the visible-text map of an HTML file
- **THEN** the content of inline `<script>` and `<style>` blocks and `data:` URIs is left out

#### Scenario: Bounded cost
- **WHEN** the site has many large files
- **THEN** the file context sent for one instruction does not exceed the fixed budget

### Requirement: Unambiguous Replacement in Uploaded Files
The system SHALL apply a literal replacement to an uploaded file only when the text to replace occurs exactly once in that file. When it occurs more than once, the system SHALL refuse the edit, change nothing, and ask for more surrounding text.

#### Scenario: Text occurs once
- **WHEN** the text to replace occurs exactly once
- **THEN** it is replaced and the site is republished

#### Scenario: Text occurs several times
- **WHEN** the text to replace occurs more than once in the file
- **THEN** the system answers with `422`, `code: "not_understood"` and a message asking the owner to include more context, and the files are unchanged

### Requirement: Honest Answer When Nothing Is Found
When the agent cannot locate the text an instruction refers to, the response SHALL be `422` with `code: "not_understood"` and guidance to quote the exact text, and SHALL NOT expose the model's raw explanation.

#### Scenario: Text not present in the site
- **WHEN** the instruction refers to text that does not exist in any file
- **THEN** the response is `422` with `code: "not_understood"`, the quota is not consumed and the files are unchanged
