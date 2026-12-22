# AGENTS.md: higgsfield-generator

Krish Raja's copy of [`higgsfield-ai/skills`](https://github.com/higgsfield-ai/skills): the one method his agents use to generate media.

Read in this order:

1. [NOW.md](NOW.md): where this copy stands and the one next action.
2. [CLAUDE.md](CLAUDE.md): structure, CLI rules, version sync and the checks. It applies to every agent, not only Claude.
3. [docs/DECISIONS.md](docs/DECISIONS.md): what was decided and why. Add a dated line when you decide something or something fails.

Rules that matter most here:

- Read [`higgsfield-generate/SKILL.md`](higgsfield-generate/SKILL.md) and [`prompt-engineering.md`](higgsfield-generate/references/prompt-engineering.md) before generating anything. Generating spends credits: never run `evals/scenarios.md` or a generate command as a test.
- Keep the distance from upstream small. Put our own additions in new files where possible, so upstream's changes keep merging.
- This repository is public. Name no private project, client or figure.
- No North Star is set. Only Krish sets one; do not invent a number.
- When you change something a reader of NOW.md needs, update NOW.md in the same pull request.
