# Contributing to IronM

Thank you for your interest in contributing to IronM! We welcome contributions from the community to help make this project better.

## 🤝 How to Contribute

### Reporting Bugs
If you find a bug, please create a new issue on GitHub. Include:
- A clear title and description.
- Steps to reproduce the issue: the page, what you tapped, or the exact question you asked.
- Your environment: the online version, or a self-hosted copy (Docker or not, and the commit), plus the model provider you use.

Cover personal data in screenshots, and never paste a real API key.

### Reporting Wrong Exercise or Food Data
An exercise recognised as a different one, the wrong muscles or equipment, nutrition numbers that are off: use the "exercise or food data is wrong" template. This is the highest-leverage report the project takes, and the fix is usually one entry in a data file.

### Suggesting Features
We love new ideas! Please open an issue to discuss your feature idea before implementing it. This helps ensure your time is well spent and the feature aligns with the project's goals.

### Security Issues
Do not open a public issue. See [SECURITY.md](SECURITY.md).

## 🧩 IronM and mirobody

IronM is an agent that runs on [mirobody](https://github.com/thetahealth/mirobody). It replaces mirobody's built-in agent through the `mirobody.agents` entry point and adds its fitness tools through `mirobody.tools` (both in `pyproject.toml`). There is **one** agent: for each question it loads a guide from `ironm_agent/skills/` and then calls tools. A second built-in agent or role will not be merged.

`vendor/mirobody/` is mirobody 1.5.8, unmodified. Lab-report terms, units, device data and uploads belong to mirobody: report and fix those [upstream](https://github.com/thetahealth/mirobody). If IronM really needs a change there, follow [vendor/mirobody/IRON-M.md](vendor/mirobody/IRON-M.md).

## 🛠️ Development Workflow

1.  **Fork the Repository**
    Click the "Fork" button on the top right of the repository page.

2.  **Clone Your Fork**
    ```bash
    git lfs install
    git clone https://github.com/YOUR_USERNAME/ironm.git iron-m
    cd iron-m
    scripts/start.sh      # first run sets up Python 3.13, PostgreSQL, .env and images (10+ minutes)
    ```
    Then open <http://127.0.0.1:18090/iron/>, sign up, and enter your own model API key under "Me → Model and API". With Docker instead: `docker compose up -d`. Setup problems are covered in [deploy/self-host.md](deploy/self-host.md).

3.  **Create a Branch**
    ```bash
    git checkout -b feature/my-new-feature
    # or
    git checkout -b fix/bug-fix-name
    ```

4.  **Make Changes**
    - Follow the existing code style.
    - Write clear and concise commit messages.
    - The backend doesn't reload by itself: restart it after changing Python code. The web app's files are read from disk on every request, so a page reload is enough for `app.js` and `style.css`.

5.  **Test Your Changes**
    ```bash
    uv run ruff check ironm_agent          # the lint gate; rule set in pyproject.toml
    uv run mypy                            # strict type check
    node --check ironm_agent/web/app.js    # if you touched the web app
    ```

    **ruff must report 0 findings**: CI runs `ruff check` (pinned to the version in `uv.lock`) on every pull request and every push to `main`. mypy isn't clean yet (47 errors on `main`) and isn't in CI: **don't add new ones**, and paste the count before and after in the PR. Fixing existing ones in their own PR is welcome.

    The maintainers' regression suite and evaluation sets are gitignored, so a clone can't run them; we run them before merging. Run IronM, try the flow you changed in the web app at phone width (about 390 px), and say in the PR what you did and what came back.

6.  **Push and Pull Request**
    ```bash
    git push origin feature/my-new-feature
    ```
    Then open a Pull Request against the `main` branch of the original repository and fill in the template.

## 📝 Coding Style

Much of this follows [mirobody's guide](https://github.com/thetahealth/mirobody/blob/main/CONTRIBUTING.md).

### Priorities, in order

1. **Correct.** A wrong answer delivered confidently is the worst outcome this project can produce: it's health and training advice.
2. **Testable.** Prefer a function that takes its inputs to one that reaches for global config at call time.
3. **Concise and precise**, in that order after the first two.

Concretely: no backwards-compatibility shims, no defensive validation for states that cannot occur, no abstraction built for one caller. Delete dead code rather than commenting it out; `git` remembers.

### Comments

**Explain why, with evidence. Never restate the code.** Chinese or English are both fine; most of the code is commented in Chinese.

```python
# Bad: says what the next line already says
# Get the user's equipment
have = equipment(items)

# Good: records the bug that motivated the line
# Read the same equipment as plan building: reading only the ticked boxes
# missed "1kg哑铃" typed by hand, so suggested weights and plans disagreed.
have = equipment(items)
```

**A stale comment is a bug.** If you change behaviour, the comments describing it are part of the change.

### Verify before you assert

**Don't reason from what the code appears to do — run it.**

- Before deleting something as unused, check its callers transitively.
- Before consolidating two implementations, confirm they behave the same, not merely similarly.
- Before repeating a claim from our own docs, test it.

### The web app

- `ironm_agent/web/app.js` is one file of several thousand lines. A later top-level `function` or `const` with the same name silently replaces an earlier one, and `node --check` won't notice: search before you add one.
- New CSS uses only the colour variables in `:root`.
- Nothing loads from external sites: no CDNs, web fonts or trackers.

### Data files

Adding or fixing an exercise is a change to three files that must list the same ids: `exercises.yaml`, `exercise_tags.yaml` and `exercise_feel.yaml`; loading fails otherwise. Append new exercises at the end: an exercise's reference number comes from its position, so never reorder or delete entries and never change an `id`. Body codes in `body_codes.yaml` are permanent too.

Write content in your own words; open datasets may inform names and structure, but don't copy text. Images are never stored in the repository: each one is listed with its author and licence in `ironm_agent/*_images.yaml`. New content stays marked `review: claude_draft` until a maintainer reviews it. Nutrition numbers cite their source.

### Documentation

Docs must match the code. A command in a README is a promise that it runs.

### Translations

The README ships in Chinese and English. Change both; if you only change one, say so in the PR so the drift is visible instead of silent.

### Commits

Explain *why*, and state how the change was verified. "fix bug" tells a future reader nothing; "the gear page read 1kg dumbbells as 'has dumbbells', so plans included dumbbell bench press" tells them everything.

## ⚖️ License
By contributing, you agree that your contributions will be licensed under the project's [LICENSE](./LICENSE) (Apache-2.0). Please also follow our [Code of Conduct](CODE_OF_CONDUCT.md).
