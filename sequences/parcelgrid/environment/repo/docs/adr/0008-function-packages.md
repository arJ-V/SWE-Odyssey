# ADR 0008: Functions carry no third-party code

Status: accepted

## Context

Every dependency in a Lambda package is something to patch, and build steps that fetch
dependencies make "what is deployed" hard to answer. Our functions need very little.

## Decision

- A function's package is its service directory plus the shared directories, zipped as they are
  in the repository (`README.md`, "How functions are packaged"). There is no build step and no
  `requirements.txt`. Functions use the Python standard library and the boto3 that the Lambda
  runtime ships.
- Configuration files are YAML, and functions read them with `common/yamlite.py`, a reader for
  the subset of YAML we use. JSON schemas are checked with `common/schema.py`.
- A packaged `.yaml` file must read the same with `common/yamlite.py` as with a full YAML
  parser. `gridctl verify` (rule `H0-packaged-yaml`) checks every packaged file, so a file that
  passes the gate means the same thing in a function as on a workstation.

## Consequences

- The deployed code of a function can be compared with the repository byte for byte.
- If a configuration file needs YAML that the reader does not understand, keep the file within
  the subset rather than teaching functions a second parser.
