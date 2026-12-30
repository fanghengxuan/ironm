# Working on IronM with a coding agent

Read this before touching the tree. It is the short version of [CONTRIBUTING.md](CONTRIBUTING.md) plus the things an agent gets wrong first.

## What this is

An AI fitness coach in Python 3.13 (FastAPI, PostgreSQL + pgvector) that runs on mirobody:

| Part | Where |
|---|---|
| The agent: answering, memory, plans, training log, diet, HTTP routes (`web_*.py`) | `ironm_agent/` |
| Guides the model loads per kind of question | `ironm_agent/skills/`, `ironm_agent/page_skills/` |
| Calculation tools (plan building, substitutes, strength, nutrition, trends) | `ironm_agent/protools/` |
| Data: exercise library, tags, feel cues, body codes, plan library, foods, evidence base | `ironm_agent/*.yaml` |
| The web app: plain JS in one file, no build | `ironm_agent/web/app.js`, `style.css` |
| mirobody 1.5.8, unmodified | `vendor/mirobody/` |

There is one agent. It replaces mirobody's through the `mirobody.agents` entry point and adds tools through `mirobody.tools` (`pyproject.toml`). Do not add a second agent, role or router.

## Setup that actually works from a source clone

```bash
git lfs install && git lfs pull     # vendor/mirobody holds git-lfs files
scripts/start.sh                    # Python env, local PostgreSQL, .env, images; then starts on :18090
```

The backend does not hot-reload: restart it after Python changes. Static web files are read on every request.

## The gates — run all three before you say "done"

```bash
uv run ruff check ironm_agent          # must be 0: CI runs it on every PR and push to main
uv run mypy                            # 47 errors on main: don't add any
node --check ironm_agent/web/app.js    # must pass
```

The regression suite (about 2,000 tests) and the evaluation sets are gitignored. A clone can't run them, so say in the PR what you ran, clicked or asked, and what came back.

## Rules that are not the defaults you would assume

- **Judgement goes to the model; numbers and safety limits go to code.** Do not add keyword or regex rules that decide for the user (whether to change a plan, how hard to train, what a pain report means). Code calculates numbers and guards emergencies, critical values, special groups, injuries and the calorie floor; everything else is the model's call.
- **Each model call in a turn costs 3–5 seconds.** Speed is the number of calls, not prompt length. Don't add a call without saying so in the PR.
- **One place for each vocabulary, one reader for each fact.** Equipment words live in `ironm_agent/gear_words.py`, and what a person owns is read by `facts.equipment`. When suggested weights read only the ticked boxes and plan building also read the typed-in extras, the two disagreed about whether someone owned dumbbells.
- **`app.js` has no modules.** A later top-level `function` or `const` with the same name silently replaces the earlier one, and `node --check` passes. A new `eatCard` once replaced the home page's and the home page stopped loading. Search before you add a name; when you replace a block, check what else it defines, then open the home, diet, plan, library and "me" pages, not just yours.
- **CSS uses only the variables in `:root`.** Global `label` is a column flexbox and global `.num` is 24 px; don't inherit them by accident.
- **Exercise data comes in threes.** `exercises.yaml`, `exercise_tags.yaml` and `exercise_feel.yaml` must list the same ids or loading raises. Append at the end: reference numbers (K9xx) are positional. Never reorder, delete or rename an `id`; codes in `body_codes.yaml` are permanent too.
- **The latest statement wins.** When memory holds two versions of the same fact, the newer one replaces the older.
- **A parameter with a fixed format is validated when the request arrives**: type, length and pattern. Anything that does not match is refused with an error, never trimmed or guessed into shape. Declare it on the request model (`Literal`, `Field(min_length=…, max_length=…, pattern=…)`).
- **A required parameter that is missing is an error.** Refuse the request; don't fill in a default, return an empty result or carry on without it.
- **A URL from a caller goes through `url_is_blocked` in `vendor/mirobody/mirobody/utils/net.py` before anything resolves or requests it.** If the server will fetch it, use `assert_public_url` or `fetch_bounded` there instead; they include the check.
- **Logs carry ids, counts, durations and type names. Never a value**: no questions, food names, weights or readings.
- **Comments say why, with evidence; never what.** Chinese or English. A stale comment is a bug and part of your change.
- **Verify, don't reason.** Before deleting "unused" code, check its callers transitively. Before repeating a claim from a README, run the command.
- **Docs are code.** The README ships in Chinese and English; change both, or say which one you left.

## When the agent answers badly: fix the cause, don't add a rule

The standing prompt (`_PROMPT` in `ironm_agent/agent.py`) is read on every turn. It grew because each mistake got one more sentence there, many of them about something that rarely comes up. Find where the mistake came from first, then change that place:

| What went wrong | What to change | Example |
|---|---|---|
| A tool is broken, so the model can't get the data | The code | Searching the chat for two words found nothing because they were joined into one. No "search first" rule fixes that |
| The model never saw what it needed | The code that builds its context | An old injury may have healed: check it against what the user said later and list it separately as possibly outdated |
| It only matters in one situation | That situation's guide in `ironm_agent/skills/`, or the tool's description | Asking how long a limit will last belongs with recording a temporary limit |
| Wrong tone or judgement of what to say | A short example conversation in place of the rules about it | How to answer someone annoyed that you forgot, without defending yourself |
| It applies to every turn, or it is a safety limit | The standing prompt | Chest pain: stop and get medical help |

Four habits keep the prompt from growing back:

1. **Record the case before touching the prompt.** Write down the exact question, the answer and what was wrong with it. Change the prompt only if the same kind of mistake shows up again in different wording or situations. Safety mistakes are the exception: fix those at once.
2. **Edit the sentence that already covers it; don't add another.** If a new one is unavoidable, remove a less useful one and say in the PR why no other place would do.
3. **The prompt has a length limit. Don't raise it to make room.** After a trim, lower the limit to match.
4. **Try removing rules, especially after changing the model.** Take one out and run the same questions: if nothing gets worse, delete it. Never do this to safety rules.

A fix counts when it holds for wording it hasn't seen, not only for the example that was reported.

## Never commit

- `.env` and anything holding a key.
- Real health data used for local testing. Use made-up data.
- The gitignored maintainers' directories (`spec/`, `evals/`, `tests/`, `app/`).

## Where things are decided

- `README.md` / `README.zh-CN.md` → what users are told IronM does, how to run it, and what data leaves the machine.
- `deploy/self-host.md` → running your own copy.
- `vendor/mirobody/IRON-M.md` → how the vendored mirobody may be changed.
- `ironm_agent/skills/` → how the model handles each kind of question.
- `ironm_agent/*_images.yaml` → where every image comes from and its licence.
- GitHub issues → the public record of bugs and decisions. Requirements are tracked by the maintainers outside the repo.
