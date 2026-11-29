## Coding guidelines

- Never generate large source files in a single tool call.
- Create a skeleton containing imports, classes and function signatures first.
- Implement functions individually using the edit tool.
- Limit each edit to approximately 100-150 lines.
- Read only relevant sections of large files.
- Avoid rewriting entire files for localized changes.
- Run syntax checks and relevant tests after changes.
- Keep reasoning concise during implementation.


## Code correctness

- Never invent library methods, constants or parameters.
- Verify APIs against supplied reference documentation.
- Prefer existing libraries over reimplementing algorithms.
- Preserve upstream algorithms and register constants.
- Specify measurement units explicitly.
- Check initialization, state transitions and error handling.
- Test runtime behaviour, not just syntax.
- Never modify tests merely to make them pass.
- Distinguish verified behaviour from assumptions.
- Never claim hardware validation without physical testing.

## Documentation

- Runnable examples must be consistent with the actual API.
- Clearly label untested examples and pseudocode.
- Keep imports and deployment instructions consistent.

