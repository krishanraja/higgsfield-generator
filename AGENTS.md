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
- When you change something a reader of NOW.md needs, update NOW.md in the same pull request.

<!-- north-star:start -->
## North Star: read it first, every session

This repository's North Star is [`docs/NORTH_STAR.md`](docs/NORTH_STAR.md): published pieces a week made with these picture and video tools.

- Read it before any work, every session, and say which part of it the task moves. If it moves nothing, say so first and let Krish decide.
- Check the state line, the first line under "Where it is right now" in `NOW.md`, and push at the intensity [the harness contract](https://github.com/krishanraja/ai-harness/blob/main/contract/north-star-metric.md) sets for its urgency.
- Only Krish changes it.
<!-- north-star:end -->
