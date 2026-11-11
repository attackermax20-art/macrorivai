# Project working agreement

## Change log

- Update `CHANGELOG.md` in the same task whenever code, configuration defaults, packaging, installation,
  or user-visible automation behavior changes.
- Add new work under **Unreleased**, grouped by its actual date, with the newest date first.
- Describe the user-visible result, the cause when useful, and the verification performed. Do not claim a
  live test when only a headless or simulated test was run.
- Do not log generated runtime data such as personal profiles, loot values, logs, recordings, or temporary
  test artifacts.
- When producing a release/update installer, move the applicable Unreleased entries to a heading containing
  the exact version and release date, and record the artifact name plus SHA-256 hash.
