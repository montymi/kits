# Contributing

Thanks for helping with kits. This page says how a change gets in.

## Before you build

Small fixes can go straight to a pull request. Ask @montymi first, in an issue, for:

- a new feature, or a change to how an existing one works
- a new dependency, or a new major version of one
- a new kit
- a change that would make an app using a kit change its code

Say who it is for and where it would go. Agreeing on the place first saves moving it later.

## Where things go

- **Each kit has its own folder**, with its own README and version.
- **The contract tests** in `template/contract/` are the kits' promises to the apps. Changing them needs the owner.
- **A security fix** raises the kit's lowest allowed version in [`floor.json`](floor.json), in the same pull request.
- **Nothing private** belongs here: this repository is public.

## Dependencies

In the pull request, say what the package is for, what you would do without it, its licence and its size.

## Before you open a pull request

```bash
scripts/kit.sh test <kit>
python -m pytest -q tests   # for a change to scripts/
ruff check template && scripts/template.sh source   # for a change to template/
```

- Add a test that fails without your change.
- Try the change yourself.
- Update the documentation the change affects.
- If a coding agent wrote it, read every line first. You are answerable for it.

## Review and release

1. Open the pull request as a draft, and mark it ready when CI is green.
2. Wait for one approval from someone else. Don't merge your own change without it.
3. Merging does not change any app. The owner releases a kit (see [Releasing](README.md#releasing)), and each app then updates its version.

Never put a password, key or token in the repository. Report a security problem privately, as [`SECURITY.md`](SECURITY.md) says.

## Licence

kits is licensed under the [MIT License](LICENSE). By contributing, you agree that your contribution is too.
