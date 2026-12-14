# 2025-11-06: A fee report nobody could read

**Duration:** the fee report of 2025-11-05 went unread until 2025-11-09. **Impact:** the day's fee
lines were not checked: no fee exceptions opened, and finance's margin review for the week missed a
day. No money moved wrongly.

## What happened

- The processor's support re-sent a corrected fee report, exported from a spreadsheet tool. The
  file was UTF-8 with a byte-order mark before the header.
- `ll-processor-files` read the header's first column as the mark followed by `charge_id`. Every
  line then had no `charge_id`, each was reported as a problem, and the file was recorded as
  processed with no lines.
- 2025-11-09 Finance-ops found the day empty in the weekly review and asked engineering.

## Why

The reader trusted the header. A file whose every line failed looked like a file with problems,
not like a file we could not read, and nothing told anyone about problems in a file.

## What changed

- The reader drops a byte-order mark before the header, and a header without every column we read
  refuses the file whole (`missing_columns`), recorded as refused in `processor_files`
  (`services/processor_files/processor_formats.py`, ADR-0027).
- `ProcessorFilesRefused` and `ProcessorRowProblems` are published per file, and a refused file
  alarms (`processor-file-refused`, `docs/runbooks/observability-alarms.md`).
- The corrected file was read again with `processor-files reprocess`.

## What we keep

The processor's files are UTF-8 by its specification. Another encoding is not guessed at: it fails
the invocation, which the function's errors alarm reports, and finance-ops asks for the file again.
