# Taste

- Values clear, unambiguous user-facing UI labels to prevent end-user confusion — when two things share a name or extension (e.g. HDFC "TXT · Delimited" vs "TXT · Text"), make the distinction explicit. Confidence: 0.8
- Tests/deploys changes on a remote server by pushing to git and pulling there (git push → pull on the server). Confidence: 0.7
- Prefers incremental delivery of new integrations: ship one entry path first (e.g. manual upload) and defer the second (e.g. email attachment ingestion) to a later pass rather than building both at once. Confidence: 0.6
