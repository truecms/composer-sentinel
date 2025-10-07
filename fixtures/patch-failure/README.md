# Patch Failure Fixture

This fixture emulates a Drupal-style Composer target where a previously valid patch no longer applies.
It is used by Sentinel integration tests to reproduce Composer patch failures deterministically.

## Contents
- `composer.json` / `composer.lock` – minimal project that requires the `cweagans/composer-patches` plugin
  and a local package, `sentinel/example-module`.
- `packages/example-module/` – local path repository representing the upstream package.
  The current source returns `'current value'` from `Example::message()`.
- `patches/outdated-example.patch` – legacy patch that expected the method to return `'legacy value'`.
- `settings.yml` – Sentinel policy file configured for this fixture (referenced by quickstart docs).

## Reproducing the Failure
Run Composer from the fixture root:

```bash
composer install --no-progress --no-ansi
```

The installation exits with an error similar to:

```
Cannot apply patch Outdated fix that no longer applies (patches/outdated-example.patch)!
```

This happens because the patch still targets `'legacy value'`, while the local
package now ships `'current value'`. Sentinel's AI helper should research the
updated patch (or confirm the patch can be removed) and retry the Composer command.

## Resetting the Fixture
The `vendor/` directory is intentionally untracked. If you run Composer locally for manual
experiments, remove `vendor/` afterwards to keep the fixture clean:

```bash
rm -rf vendor/
```

(No other files should change between runs.)
