# Public source and maintenance

The public CrossCheck demonstrator is [Methos801/crosscheck-public](https://github.com/Methos801/crosscheck-public). Its source version is **0.2.2.dev0**, licensed under MIT. It presents the architecture, implementation, synthetic mechanism demonstrations and narrated walkthrough for technical review.

The public repository begins with selected reviewed files and fresh history. The original development repository remains private. The [live presentation](https://methos801.github.io/crosscheck-public/) is hosted on GitHub Pages. Public source and a hosted static presentation do not establish a final package release, a PyPI distribution or an operating AI review service.

## Get the source and view the presentation

**[Open the presentation directly](https://methos801.github.io/crosscheck-public/)** for the narrated walkthrough, interactive recorded examples and embedded source reader. Viewing it requires no checkout, terminal, model account or API key. The presentation URL opens the experience; the [repository URL](https://github.com/Methos801/crosscheck-public) opens GitHub's source view.

For an optional local copy, with Git and Python installed, obtain the public checkout:

```bash
git clone https://github.com/Methos801/crosscheck-public.git
cd crosscheck-public
python -m http.server 8765 --bind 127.0.0.1 --directory docs
```

Visit http://127.0.0.1:8765/. The server keeps that terminal occupied while the presentation is available. Press **Ctrl+C** to stop it and regain the prompt, or leave it running and open a second terminal for other commands. Serving the page locally does not deploy it, and stopping this server does not affect the hosted presentation.

Start with the [portfolio route](portfolio-guide.md), then inspect the [preparation validation](preparation-validation.md), [evidence distinctions](evidence-and-claims.md), source reader and files selected by `docs/public-export-manifest.json`.

## Reproduce the mechanisms

From the checkout root, with Python 3.11 or newer and Git available:

```bash
python demos/run_resource_demo.py
python demos/run_demo.py
python scripts/prepare_public_export.py
```

The demonstrations use synthetic source and recorded or synthetic resource inputs. They do not require a provider key or model service. The final command validates the reviewed selection without creating another directory.

Install test dependencies and run the regression suite as described in [Contributing](../CONTRIBUTING.md). The [public CI workflow](https://github.com/Methos801/crosscheck-public/actions/workflows/ci.yml) supplies build, installed-package smoke and regression results for the actual public commits. Read the observed outcome and environment; source availability alone does not qualify every native host.

## The history and selection boundary

A normal clone of this public repository is appropriate for public development. A clone of a private development branch retains that private ancestry. Future imports from private work must use a reviewed file snapshot and must not change the private checkout's remote and push its history here.

The exporter copies only explicitly selected current file bytes and their manifest. It excludes the source Git database, commits, branches, remotes, unlisted local files, local ledgers and protected credential files. A manifest records selection and integrity; it does not independently establish ownership, confidentiality or correctness.

Repository attributes keep reviewed text files on LF line endings across Windows and POSIX checkouts. The page and manifest generators preserve those endings so an ordinary clone can satisfy the same byte hashes.

## Make a reviewed snapshot

To materialize the current selection for a separate review or permitted import, choose the following absent or empty directory outside the source checkout:

```bash
python scripts/prepare_public_export.py ../crosscheck-reviewed-export --initialize-git
```

The exporter checks each listed file's size and SHA-256 before writing. It refuses path traversal, protected credential/runtime paths, symlinks, duplicate paths, changed source and unsafe destinations. The manifest is excluded from its own hash list and copied separately from the validated input bytes.

The optional flag initializes a new empty `main` repository in the export. It creates no commit, adds no remote and publishes nothing. Omitting the flag produces an ordinary directory without a Git database.

Inspect the new directory:

```bash
cd ../crosscheck-reviewed-export
git status --short
git remote -v
```

There should be no remote. `git rev-parse --verify HEAD` should report that no commit exists. This export is a separate snapshot; it does not replace the existing public repository or its history.

## Maintain the public edition

Keep each update scoped to an actual defect, useful capability or documentation correction. Review imported material, preserve legitimate notices and keep client, firm, private-session and credential material out of the public selection. A public update must not silently mirror unreviewed private work.

After changing selected files, run the affected checks, rebuild the complete source reader and refresh the existing selection from the repository root:

```bash
python scripts/build_showcase.py
python scripts/refresh_public_manifest.py
python scripts/prepare_public_export.py
```

The refresh command updates hashes only for paths already selected. Add any new path deliberately after reviewing its content. It never sweeps untracked files into the export, and a hash refresh does not replace source or confidentiality review.

Review the resulting diff, commit the intended changes through the public repository's normal development workflow, and inspect CI and the Pages deployment on the resulting commit. Check the public README, live page, relative links, license, source tree and media after publication. Keep dated preparation evidence distinct from newly executed checks. In particular, a README change alters package metadata and does not inherit an older wheel's exact hash.

## Presentation hosting, license and support

GitHub Pages serves `docs/index.html` and its supporting files from the public repository's `main` branch, `/docs` folder. The repository About website and README link to https://methos801.github.io/crosscheck-public/. Use that presentation URL in applications or portfolio links when the intended first view is the demonstration. GitHub's repository URL continues to show the repository itself.

The page is static: videos, recorded mechanism outputs and selected complete source files are served to the browser. It does not start the Python review engine, connect to a model service or inspect a visitor's machine. The runnable fixtures and installation instructions remain available in the source repository. GitHub hosts the page independently of any local terminal or preview server.

The [MIT License](../LICENSE) applies to this edition. Copyright (c) 2026 Jacob Davis. Preserve the copyright and permission notice and any required third-party notices when redistributing.

Use [Support](../SUPPORT.md) for ordinary usage and bug reports. For sensitive findings, follow [Security](../SECURITY.md); verify private vulnerability reporting in the actual repository before describing that route as active.

Publishing a package, announcing the project or adding sponsorship remain separate choices. Experimental host adapters and evidence limits remain visible in the public source edition.

## Containment and proportionate follow-up

Correct a concrete defect with a reviewed change and meaningful regression. Preserve failed checks as history and record what the correction actually exercised. A public file can be corrected or removed, but public copies cannot be assumed to disappear. Address an actual exposure directly if one is found.

Add native-host qualification or a paired cost/quality study when those claims become useful. The current advisory demonstrator shows its design through source and reproducible mechanisms without implying production support or measured comparative gains.
