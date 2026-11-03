## Purpose

Reduz os tokens do inventário enviado ao LLM do customizador sem comprometer a exatidão das chamadas de ferramenta.

## ADDED Requirements

### Requirement: Compression is optional and off by default
The system SHALL send exactly the request it sends today unless prompt compression is explicitly enabled, SHALL offer a mode that only serialises the inventory compactly without any extra package, and SHALL work without the compression package installed.

#### Scenario: Default
- **WHEN** compression is not enabled
- **THEN** the request to the provider is byte-identical to a request built without the feature

#### Scenario: Compact mode
- **WHEN** the compact mode is enabled
- **THEN** the inventory is serialised without spaces, carries the same data, and no extra package is needed

#### Scenario: Package missing
- **WHEN** compression is enabled but the package is not installed
- **THEN** the customization proceeds with the original inventory and the usage log records that compression was unavailable

### Requirement: Only the item list is compressed
The system SHALL pass only the catalog item list of the inventory to the compression library, and only when the inventory exceeds a configured minimum size, and SHALL NOT alter the system prompt, the tool catalog, the user's instruction, the menu, the text keys or the file names.

#### Scenario: Small inventory
- **WHEN** the inventory is below the minimum size
- **THEN** it is sent unchanged and the library is not run

#### Scenario: Large inventory
- **WHEN** the inventory exceeds the minimum size
- **THEN** only the item list is compressed and the instruction, menu, keys and file names are sent verbatim

### Requirement: Exact items survive or the original is used
The system SHALL verify that every catalog item of the original inventory comes back with the exact identifier and the exact title and that the count matches, and SHALL send the original inventory when any item is altered or missing, when compression fails, or when it exceeds its time limit.

#### Scenario: Identifier lost
- **WHEN** the compressed item list is missing an identifier or alters a title
- **THEN** the original inventory is sent and the event is logged

#### Scenario: Compressor error
- **WHEN** the compressor raises an error or is too slow
- **THEN** the original inventory is sent and the customization is not delayed beyond the limit

### Requirement: Compression keeps data on the machine
The system SHALL run compression inside the engine process, SHALL NOT make network requests for it, and SHALL disable the compression library's telemetry and update checks before it is loaded.

#### Scenario: Offline
- **WHEN** compression runs
- **THEN** no connection to the compression vendor or to any package index is made

#### Scenario: Telemetry disabled
- **WHEN** the library is imported
- **THEN** its telemetry and update-check switches are already off

### Requirement: Savings are measured and gate activation
The system SHALL record in the usage log whether compression ran, the tokens before and after, and any fallback reason, SHALL base cost accounting on the tokens the provider reports, and SHALL be enabled in production only after the golden-set evaluation shows no loss of tool accuracy and a minimum saving on large catalogs.

#### Scenario: Logged
- **WHEN** a customization runs with compression
- **THEN** the usage record carries the compression flag, the estimated tokens saved and no site content

#### Scenario: Evaluation gate
- **WHEN** the live evaluation with compression scores lower tool accuracy than without
- **THEN** compression stays disabled and the result is recorded
