#!/usr/bin/env bash
# Stop hook — runs after every Claude Code session.
# Prints a one-line reminder if code changed but docs didn't.

cd "$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0

changed_code=$(git diff --name-only HEAD 2>/dev/null | grep -cE '\.(py|tsx|ts|kt|kts|sql)$' || true)
changed_code=$((changed_code + $(git ls-files --others --exclude-standard 2>/dev/null | grep -cE '\.(py|tsx|ts|kt|kts|sql)$' || true)))
changed_docs=$(git diff --name-only HEAD 2>/dev/null | grep -cE '(CLAUDE\.md|ROADMAP\.md|docs/ctx/)$' || true)

if [ "$changed_code" -gt 0 ] && [ "$changed_docs" -eq 0 ]; then
  echo "📝 Add row to CLAUDE.md §Recent changes · tick ROADMAP.md · update relevant docs/ctx/*.md"
fi
