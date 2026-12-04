# Contributing

Read AGENTS.md and the product contracts first. Keep business code original, scope changes to real behavior, preserve source pointers and explicitly report unsupported conversions. Add meaningful regression cases for changed semantics.

Do not run project tests locally for this workstream. Push a stage commit to the authorized user repository and read the remote CI/JUnit result. CI uses fixtures and mocked transports, not real model keys. Keep author pairing, old tags and other contributors' uncommitted work.
