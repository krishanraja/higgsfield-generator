# CLAUDE.md — Higgsfield Skills

## What this is

Krish Raja's copy of [`higgsfield-ai/skills`](https://github.com/higgsfield-ai/skills). [README.md](./README.md) says how it differs from upstream and how to check for drift.

Skills that drive the [`higgsfield` CLI](https://github.com/higgsfield-ai/cli) — image/video generation, narrated explainers, browser games, Marketing Studio, Virality Predictor scoring, Soul Character training, branded product photography, marketplace cards, and full-stack websites.

```
higgsfield-soul-id     →  trains identity, returns reference_id
higgsfield-generate →  consumes reference_id, plus 30+ models, plus Marketing Studio
higgsfield-product-photoshoot  →  self-contained, brand visuals via gpt_image_2
higgsfield-marketplace-cards  →  marketplace main, secondary, and A+ style images
higgsfield-websites  →  build/edit/deploy full-stack sites via `higgsfield website …`
higgsfield-faceless-video  →  narrated video assembled from audio and video blocks
higgsfield-motion-layer  →  exact titles, charts, maps and transitions laid over a finished video (this copy only)
```

## Repository structure

```
higgsfield-generator/                  # upstream: skills/
├── README.md                          # public-facing description
├── INSTALL.md                         # human-facing install (5 options)
├── INSTALL_FOR_AGENTS.md              # agent-driven install runbook
├── CONTRIBUTING.md                    # PR workflow + checklist
├── CLAUDE.md                          # this file
├── AGENTS.md                          # entry file for every agent (this copy only)
├── NOW.md                             # where this copy stands (this copy only)
├── docs/DECISIONS.md                  # decisions and failures (this copy only)
├── COOKBOOK.md                        # end-to-end recipes
├── VERSION                            # repo-wide version
├── LICENSE
├── setup                              # bash, idempotent first-time install
├── scripts/
│   └── update-check.sh                # opt-in version check
├── .claude-plugin/
│   ├── marketplace.json               # Claude Code marketplace
│   └── plugin.json
├── .codex-plugin/plugin.json          # Codex
├── .cursor-plugin/plugin.json         # Cursor
├── .github/
│   ├── workflows/validate-skills.yml  # CI: frontmatter, version sync, refs, orphans
│   ├── workflows/video-assembly.yml   # CI: FFmpeg video tests, the generation record, paid-job safeguards, the motion layer (this copy only)
│   ├── ISSUE_TEMPLATE/
│   ├── pull_request_template.md
│   └── CODEOWNERS
├── higgsfield-generate/
│   ├── SKILL.md
│   ├── scripts/                       # this copy only: paid_job.py, record_generation.py, check_model_notes.py, tests/
│   └── references/
│       ├── model-catalog.md
│       ├── prompt-engineering.md
│       ├── media-inputs.md
│       ├── workflows.md
│       ├── marketing-{ad-references,avatars,brand-kits,dtc-ads,modes,products,setup-items}.md
│       ├── paid-job-safeguards.md     # this copy only
│       ├── generation-record.md       # this copy only; the faceless-video skill carries the same file
│       └── troubleshooting.md
├── higgsfield-soul-id/
│   ├── SKILL.md
│   └── references/{photo-guide,troubleshooting}.md
├── higgsfield-product-photoshoot/
│   └── SKILL.md
├── higgsfield-marketplace-cards/
│   └── SKILL.md
├── higgsfield-websites/
│   ├── SKILL.md
│   └── references/                    # stack, wow-maker, auth, fnf-sdk, seo-*, security-*
├── higgsfield-faceless-video/
│   ├── SKILL.md
│   ├── scripts/
│   └── references/
├── higgsfield-video-explainer/
│   └── SKILL.md
├── higgsfield-brandkit/
│   ├── SKILL.md
│   ├── agents/
│   ├── scripts/
│   └── references/
├── higgsfield-youtube-thumbnail/
│   ├── SKILL.md
│   ├── agents/
│   └── references/
├── higgsfield-motion-layer/           # this copy only
│   ├── SKILL.md
│   ├── scripts/                       # motion_layer.py and its tests
│   ├── references/
│   ├── hyperframes-pin/               # the one HyperFrames version it renders with, and its lock file
│   ├── data/                          # the built-in map outline and where it comes from
│   └── examples/
├── evals/                             # dev-only test infrastructure
│   ├── README.md
│   └── scenarios.md
└── assets/                            # logo, icon, demo GIFs
    └── README.md
```

## API conventions

All skills route through one binary: the [`higgsfield` CLI](https://github.com/higgsfield-ai/cli). **Do not call `api.higgsfield.ai` directly with curl.** The CLI handles auth, retries, polling, schema validation, and auto-uploads. Skipping it bypasses critical behavior.

- Auth: `higgsfield auth login` (device-flow, persists to `~/.config/higgsfield/credentials.json`).
- Pattern: `higgsfield <noun> <verb>` — e.g. `higgsfield generate create`, `higgsfield soul-id create`, `higgsfield product-photoshoot create`, `higgsfield marketing-studio products fetch`.
- One-shot create+wait: `higgsfield generate create <model> ... --wait` blocks until terminal and prints the result itself (media URL or Virality Predictor text summary). Prefer this over the legacy two-step `create` → `wait`. Tunables: `--wait-timeout`, `--wait-interval`. `product-photoshoot create` waits internally — no `--wait` needed.
- Machine output: add `--json` to any command for parseable output.
- Media inputs: every `--image`, `--start-image`, `--video`, etc. flag accepts a local path (auto-uploaded) OR a UUID (upload id or previous job id).
- Source of truth: never invent model or workflow names. Run `higgsfield model list` for the live model catalog and `higgsfield workflow list` for public workflows. Reference catalogs in `references/model-catalog.md` and `references/workflows.md` are mappings (intent → command), not the database.
- Explainer presets are live CMS data: list them with `higgsfield preset list video-explainer` and import a chosen style with `higgsfield preset resolve video-explainer <id>`. Never embed the catalog in a skill.
- Animation actions are live server-managed data: search them with `higgsfield preset list animation-action`; never embed the catalog in a skill.

## Model and workflow knowledge

When FNF adds a model executor or chain executor, update the generate skill knowledge instead of relying on memory.

For models:
- Update `higgsfield-generate/references/model-catalog.md` with the model's purpose and provider.
- Update `higgsfield-generate/references/media-inputs.md` only for unusual media roles, transforms, single-media limits, video analysis, 3D, or audio.
- Update `higgsfield-generate/SKILL.md` only when model routing/defaults change.
- A model read from anywhere but the CLI goes in the catalog's "Seen in the live list, not yet confirmed" table with its dated label, and is never a default. Confirm with `higgsfield model list --json > models.json`, then `python3 higgsfield-generate/scripts/check_model_notes.py --models models.json`.

For workflows:
- FNF may call these "chains"; public docs and user-facing instructions call them "workflows".
- Verify public exposure with `higgsfield workflow list` and inspect schema with `higgsfield workflow get <workflow_name>`.
- Update `higgsfield-generate/references/workflows.md` with the use case, create command, cost command when available, and result retrieval.
- Use public command shapes: `higgsfield generate workflow <workflow_name> ... --wait`, `higgsfield generate cost workflow <workflow_name> ...`, and `higgsfield generate get/wait <job_id>`.
- Do not add workflow-only entries to `model-catalog.md`.
- Discover public workflows with `higgsfield workflow list`; all listed workflows support `generate workflow`. Do not mention `game_character_creator` unless the CLI exposes it publicly and the user explicitly asks for it.

## Paid jobs and the generation record (this copy only)

- Every paid job follows the four safeguards in `higgsfield-generate/references/paid-job-safeguards.md`: media per job type, changed settings shown first, cost quoted first, waiting stopped on a real failure with the job id kept. `higgsfield-generate/scripts/paid_job.py` carries them. One approved quote pays for one job: the script marks the quote before it submits and refuses it a second time.
- Every generation is recorded with `record_generation.py` (piece, job id, model, credits, time) in `<out>.generations.jsonl` beside the assembly receipt; see `generation-record.md` in either skill. A published piece counts toward the North Star only when its public link is recorded there too.
- `record_generation.py` and `generation-record.md` live in both `higgsfield-generate` and `higgsfield-faceless-video`, because skills install alone. Change one, copy it to the other; `test_generation_record.py` fails when they differ.
- The tests use made-up jobs and a stand-in for the CLI. Never test these scripts against the real CLI: that spends credits.

## The 300-line rule

Each `SKILL.md` should aim for under 300 lines. Skill files are loaded into the agent's context whenever the skill triggers — every line costs latency and tokens.

**The test:** if removing a section from `SKILL.md` would NOT break the agent's ability to decide what to do next, it belongs in `references/`. If it WOULD break decision-making, it stays.

**What stays in SKILL.md:**

- Frontmatter (`name`, `description`, `argument-hint`, `allowed-tools`).
- Stage flow overview — what stages exist, when to enter each.
- Decision trees — model selection, mode selection, target detection.
- UX rules that apply on every turn.
- Short pointers: `See references/X.md for details`.

**What moves to references/:**

- `higgsfield` command examples and full flag tables.
- Asset classification tables and routing matrices.
- Prompt galleries and style preset libraries.
- Error handling patterns and troubleshooting trees.
- Anything an agent only needs once, after deciding the path.

## Self-contained skills

Each skill folder is **independent**. No `../` parent-directory references. Every file in `references/` is reachable from that skill's `SKILL.md`. This lets each skill install standalone via `gh skill install higgsfield-ai/skills <skill-name>`, even though we ship them together.

If two skills happen to share a doc (e.g. both `higgsfield-generate` and `higgsfield-soul-id` have `troubleshooting.md`), keep separate copies. Drift between skills is acceptable as long as each skill is internally consistent. CI verifies self-containment on every PR.

## Version sync

A single repo-wide version must match every skill and plugin manifest:

- `VERSION` — the source of truth.
- `higgsfield-generate/SKILL.md` — `version:` in frontmatter.
- `higgsfield-soul-id/SKILL.md` — `version:` in frontmatter.
- `higgsfield-product-photoshoot/SKILL.md` — `version:` in frontmatter.
- `higgsfield-marketplace-cards/SKILL.md` — `version:` in frontmatter.
- `higgsfield-faceless-video/SKILL.md` — `version:` in frontmatter.
- `higgsfield-video-explainer/SKILL.md` — `version:` in frontmatter.
- `higgsfield-brandkit/SKILL.md` — `version:` in frontmatter.
- `higgsfield-websites/SKILL.md` — `version:` in frontmatter.
- `higgsfield-youtube-thumbnail/SKILL.md` — `version:` in frontmatter.
- `higgsfield-motion-layer/SKILL.md` — `version:` in frontmatter.
- `.claude-plugin/marketplace.json` — `plugins[0].version`.
- `.claude-plugin/plugin.json` — top-level `version`.
- `.codex-plugin/plugin.json` — top-level `version`.
- `.cursor-plugin/plugin.json` — top-level `version`.

CI fails if any drift. Don't bump versions by hand on feature branches — let release automation handle it on merge to `main` (when wired up).

## Skill chaining

Skills communicate through return values, not implicit state.

- `higgsfield-soul-id` returns a `reference_id` (Soul Character).
- `higgsfield-generate` consumes it via `--soul-id` for Soul-aware models (`text2image_soul_v2`, `soul_cinematic`) or as `custom` avatar in Marketing Studio.
- `higgsfield-product-photoshoot` does not chain — it owns its own pipeline.
- `higgsfield-marketplace-cards` does not chain by default; it can reuse an existing main image job through `--main-job`.
- `higgsfield-faceless-video` owns narrated videos: live style selection, narration, scene generation, and local assembly. Generic short video generation stays in `higgsfield-generate`.
- `higgsfield-motion-layer` follows a finished video and does not generate. It reads the assembly receipt `higgsfield-faceless-video` leaves beside its video, lays exact graphics over the video before captions are burned, and carries the generation record to the new file. It is the only skill that runs HyperFrames, pinned to one version, and it runs only that tool's render command: never its publish, share, cloud, auto or sign-in commands.
- `higgsfield-websites` owns browser games (`--type game`): game-wide design, assets, build, verification, and deployment through `higgsfield website deploy`.

When the user asks for both identity AND output in one request ("train Soul on these photos AND make a video of me"), run `higgsfield-soul-id` first, then `higgsfield-generate`. Don't batch-ask questions across skills — finish Soul, then start the video conversation.

## Adding a new skill

See [CONTRIBUTING.md](./CONTRIBUTING.md) → "Adding a new skill". TL;DR: new top-level `higgsfield-<name>/SKILL.md` folder, follow the existing frontmatter convention (`Use when` triggers, `Chain` rules, `NOT for` boundaries), update `marketplace.json`, update `README.md`.

## Eval discipline (when running evals)

When data exists, fix it in place:

> **Key Decisions (Do Not Revisit Without Data)**
>
> [Empty for now. Each entry should be a defended choice — "X over Y because: Z% on metric M across N runs." Adding here means the next contributor cannot revert without showing other numbers.]

Until then, treat any major default (model selection, mode selection, prompt enhancer behavior) as conventional rather than empirical.

## Related projects

- [`higgsfield` CLI](https://github.com/higgsfield-ai/cli) — the binary every skill drives.
- [Agent Skills spec](https://agentskills.io/specification.md) — frontmatter format and validation.
