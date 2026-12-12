# Taste
- Values clear, unambiguous user-facing UI labels to prevent end-user confusion — when two things share a name or extension (e.g. HDFC "TXT · Delimited" vs "TXT · Text"), make the distinction explicit. Confidence: 0.8
- Tests/deploys changes on a remote server by pushing to git and pulling there (git push → pull on the server). Confidence: 0.7
- For debugging, profiling and validating fixes, wants the agent to drive a real browser session (agent-browser) against the live/locally-running app and let the user log in there itself, rather than asking the user to hand over URLs/credentials or hand back logs — the agent should measure and verify "from its side". Confidence: 0.8
- When the agent opens a browser to drive the app, expects it to be a visible/headed window he can see and interact with on his own screen — headless sessions he can't find are a correction-worthy mistake. Confidence: 0.7
- Prefers incremental delivery of new integrations: ship one entry path first (e.g. manual upload) and defer the second (e.g. email attachment ingestion) to a later pass rather than building both at once. Confidence: 0.6
- Expects autonomous audit-and-fix passes on the repo: proactively hunt bugs in logic, security issues, and visual inconsistencies, and fix them — but without breaking existing behaviour. Confidence: 0.8
- Wants commits to carry a substantive, descriptive message (summarising what changed and why, with impact) rather than a terse one-liner — "push with good commit message" is stated explicitly. Confidence: 0.55
- Wants the repo README kept current as a cumulative changelog: every feature/fix added since the original upstream fork baseline documented there, updated as part of the same commit/push rather than as a separate later task. Confidence: 0.6
