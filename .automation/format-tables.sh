#!/usr/bin/env bash
set -ex

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}/.."
echo "format-tables.sh: Formatting markdown tables from $(pwd)..."

# -prune: never read the content of the excluded folders, much slower than the formatting itself.
# .claude/worktrees contains other checkouts of the repository
list_markdown_files() {
  find . \( -name node_modules -o -name .venv -o -name .automation -o -name site -o -name .git -o -path ./.claude/worktrees \) -prune \
    -o -name "*.md" -print0
}

if [[ -z "${CI}" ]]; then
  echo "Formatting tables by using npx markdown-table-formatter..."
  # npx looks for the latest version only once, whatever the number of calls of the formatter
  list_markdown_files | npx --yes --package markdown-table-formatter@latest -- xargs -0 -n 200 markdown-table-formatter --verbose
else
  echo "Formatting tables by installing markdown-table-formatter..."
  npm i markdown-table-formatter@latest -g
  list_markdown_files | xargs -0 -n 200 markdown-table-formatter --verbose
fi
echo "End formatting markdown tables"
