# Decisions and failures

Newest first. One dated line each: what was decided or went wrong, why, and what stops it happening again.

- 2026-12-25 **The first North Star number** (Ruling, Krish): ten published pieces a week made with these tools, by 29 March 2027. He said yes to a draft he was shown. Making more never counts by itself, because it spends credits.
- 2026-12-22 **Our own checks go in our own files.** Upstream removed FFmpeg from its check on 2026-10-27 to keep it free of dependencies, which left two video helper tests that nothing ran. They run in `video-assembly.yml`, so `validate-skills.yml` can keep following upstream.
- 2026-12-22 **Krish owns every path here.** `CODEOWNERS` named upstream's team, which has no access to this repository, so review requests reached nobody.
- 2026-12-21 **This is a copy, and it says so** (#6). README.md states whose copy it is, what it adds and how to check for drift.
- 2026-12-07 **Merged branches are swept weekly** by the shared workflow from ai-harness (#2). Unmerged ones are kept until Krish approves their removal.
- 2026-11-17 **Marketing Studio V2 and workflow discovery guidance added** on top of upstream `2700040`.
