# Security and data boundary

The current CLI reads one selected, bounded JSON file. It does not contact API servers, resolve remote references, call models or execute imported code. Invalid/unsupported contract structures remain explicit blocking issues.

Do not put credentials in specification examples or commit them. Do not deploy the future local workspace as a public multi-user service without real authentication and isolation. Report reproducible concerns privately to the author contact in README; do not include real secrets in reports.
