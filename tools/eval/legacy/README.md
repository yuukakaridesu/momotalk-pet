# legacy/

One-off patch scripts that have already been applied and are kept only for
provenance. They are stored as .txt so they are not mistaken for runnable tools
and do not break python -m compileall.

- fix_baseline_issues.py.txt - added the missing synonyms to the golden set
  (財務担当, 健康, 使い道, 日本語のみ, ...). Its effects live in
  ../golden_set.json; the script itself was later mangled by an in-place edit
  and is not worth repairing.
