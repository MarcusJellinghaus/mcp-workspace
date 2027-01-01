# Step 8: Docs

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_8.md`. Implement step 8 only. Check each statement against the code from steps 1 to 7.

## WHERE

- `docs/github-traffic.md`, `README.md`, `docs/release-notes.md`
- Docstrings in `traffic_log.py`, `config.py`, `tools/traffic_log_report.py`, `tools/traffic_log_data.py`: fix only what is stale.

## WHAT

`docs/github-traffic.md`:

- Line format: the `size` field in the format line, the example and the field list (decoded body in UTF-8 bytes; binary body by byte length; `0` for a 304; `-` without a read body: no response, retry, `ERR`, streamed). `|` inside a field is written as `%7C`.
- The size is not the network transfer (gzip).
- Redirect and 202 hops repeat the final body's size. This holds only for requests through PyGithub.
- Fields are only ever appended at the end; readers ignore additional ones.
- 304 handling: not in "logged", "explained" or "top command"; shown in a `304` column; its `used` still counts for "spent". That 304 answers are free rests on GitHub's documentation until the measurement in #543.
- Warnings: unreadable `config.toml` (once per problem, retried on the next request, no file content), and unreadable log lines in the report (counted over the selected files, not `--last`).
- `>100%`: a second cause is GitHub's two `core` counters of one token resetting within 5 s.
- Report: `--sort size`, the `bytes` / `avg` columns, and the second script file.

`README.md`:

- `traffic_log` bullet: replace "Read once per process" with: read once per process, except that an unreadable `config.toml` logs a warning and is read again on the next request.
- "GitHub traffic log" section: only the size of a body is written.

`docs/release-notes.md`: a new top section, "Next minor release — traffic log: config warning, response size, 304 answers (#542)". Name the 13th field (parsers that require 12 fields must change), the config warning and the report changes.

## HOW / ALGORITHM / DATA

Not applicable.

## TESTS

- None to write.
- Slow or integration tests: none.
