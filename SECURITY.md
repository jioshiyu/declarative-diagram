# Security policy

## Supported versions

Security fixes are applied to the latest published 0.1.x release.

## Reporting a vulnerability

Please **do not** open a public issue. Use GitHub's private vulnerability
reporting:

https://github.com/jioshiyu/declarative-diagram/security/advisories/new

Include:

- affected version;
- a minimal IR/override file if the issue is in parsing;
- the command and output;
- whether the issue can write outside the requested paths.

The engine parses YAML/JSON and optional remote subflow sources. It does not
execute arbitrary code from the IR. External `source:` URLs are denied unless
explicitly allowed with `--source-url-allow`, and local sources are restricted
to the root IR directory plus `--source-root`.
