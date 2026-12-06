# pyIPATool version collector (public)

Fills a GitHub repository (as example - [pyIPATool-VerRepo](https://github.com/SoulRune/pyIPATool-VerRepo))
with the version catalog the pyIPATool web server shows (`--catalog-repo`).

It uses the [pyIPATool-WebUI](https://github.com/SoulRune/pyIPATool-WebUI) project's own code (`ipatool_api`) for everything:
install that project's `requirements.txt` (with Unicorn, needed for sign-in)
into the Python you run the collector with, and set its folder in Settings
(or `--project`, `PYIPATOOL_DIR`).

Entire interface of tool is in my native language and it was originally made for my personal use, but now published.

## Setup

1. A repository for the catalog (e.g. `you/ipa-catalog`) with a first commit
   on `main`.
2. Fine-grained GitHub tokens limited to that repository: *Contents:
   Read and write* for the collector, *Read-only* for a web server reading a
   private repository.

## Window

```
python collector_gui.py (also you can set venv python path from WebUI folder)
```


Tabs: **Поиск** (search by name, region, platform), **Приложения** (the list
to collect), **Версии** (an app's catalog file as a table, CSV export),
**Настройки**, **Журнал**. Settings are shared with the console version
(`~/.ipatool/collector/settings.json`).

- **Profiles**: one Apple ID sign-in each (`~/.ipatool/collector/profiles/<name>`);
  the "Профиль" row switches, "+" adds, "Удалить" forgets.
- **Search in the list** ("Найти в списке"): by app id, bundle id, name or
  profile, several words at once; other rows are only hidden ("Собрать все"
  still collects the whole list, "Собрать выбранные" the selected shown ones).
- **Apps list**: names next to the ids (cached in `app_names.json`) and the
  catalog's counts: Собрано (ok), Потеряно (lost), Неизвестно (unknown); "-"
  means no catalog file yet. "Вверх" / "Вниз" (Ctrl+Up / Ctrl+Down) set the
  order that is collected. "App Store" opens the selected apps in the App
  Store. With "Хранить список приложений и в репозитории"
  the list is also kept in the repository (`collector/apps.json`) and shared
  between computers.
- **Profiles per app**: the "Профиль" column says which Apple ID collects the
  app. New apps get the profile chosen at the top; "Текущему профилю" moves
  the selected ones to it; "(текущий)" means whichever profile is chosen.
  "Собрать все" / "Собрать выбранные" switch between the profiles by
  themselves, one after another (the current one first). In the
  repository's list an app's account is a hashed tag, not the profile name or
  the Apple ID; another computer matches it to its profile with the same Apple
  ID, and shows "(не на этом ПК)" (not collected there) if it has none.
- **Версии**: version, the label the App Store showed for it ("В App Store";
  it can differ from the app's own). Only the version on sale has a reliable
  label, so each version keeps the one from the time it was on sale; versions
  recorded earlier have none. Build, release date, size, minimum OS, status, and
  Apple's answer for refused versions (the selected row's full text under
  the table).
- **Sorting**: a heading click sorts ascending, descending, then back to the
  original order; versions compare part by part (1.10 after 1.9).
- **Theme**: системная, светлая or тёмная, applied at once; message and file
  dialogs and (where the system allows) the title bar follow it.
- **Clipboard**: Ctrl+C/V/X/A in any keyboard layout and a right-click menu
  everywhere; in tables it copies the row, the column clicked (name, app id,
  bundle id, version...) or any other column of the selected rows.

## Console

```
set CATALOG_RW_TOKEN=github_pat_...
python collect_versions.py --repo you/ipa-catalog --profile main ^
    --email you@example.com --app 1098342019 --app com.example.other
```

Saved settings are the defaults. Each app is collected with the profile
assigned to it in the window; `--profile NAME` collects everything with that
one profile instead. `--saved-apps` collects the saved list,
`--from-catalog` every app the repository has, `--apps-file` a list from a
file. `--sign-in` only signs in (before scheduled runs).

When a new collector starts recording something more about each version,
the older records get it by themselves: every run re-checks up to 300 of
them (newest first, "Дозаполнять записи старого сборщика", `--backfill N`),
so no full re-check is needed and runs stay short.

Options: `--refresh` re-checks `ok` versions, `--recheck` all `lost` ones
(those older than 7 days are re-checked anyway, `--recheck-after DAYS`),
`--include-community` also checks ids only community catalogs know,
`--max-versions N`, `--delay` (default 1.5 s: the pause between requests to
Apple after it rate-limits or fails; 0.5 s until then), `--dry-run` writes JSON files
locally instead of committing, `--proxy` like the web server.

Exit codes: 0 ok, 2 configuration, 3 no Arcade subscription, 4 sign-in,
5 some apps failed or the run was stopped.

## What a run does

0. Asks Apple's public lookup about all the apps at once (150 per request)
   and downloads the whole catalog in one go. An app whose App Store version
   and date are the same as at its last full check, with nothing left to
   re-check, is skipped without asking Apple anything ("unchanged in the App
   Store"); "Перепроверять ok" / "lost" turn that off.
1. Asks Apple for the app's version list. For Arcade games refused at the
   current version it retries pinned to versions the catalog confirmed, then
   to community ids, newest first (`--probes`, default 30).
2. Asks for the details of every version not recorded yet: `ok`, `lost`
   (Apple refuses it to this account) or `unknown` (not checked: network,
   rate limit).
3. Merges into `apps/<appId>.json` (a concurrent change is merged, not
   overwritten) and commits it, if something besides check times and error
   wording changed. Files where only the check times changed go into one
   common commit at the end of the run ("checked, no changes: N apps"), so
   the catalog shows they were checked. If that commit fails, the times are
   kept locally (`check_stamps.json`) and go into the next commit of the file.

**Sign-in.** The token is tied to the User-Agent that signed in; the
collector notices a change and asks for a new sign-in. An expired session is
renewed with the saved password; only if that's impossible (2FA needed,
password changed) it asks. No code after the password usually means the
password is wrong (Apple answers both the same way).

**No license on the Apple ID** (Apple's 9610): the Apple ID never got the
app. An Arcade game is "got" once per Apple ID, even if it's played on a
device: the download route this tool uses checks the Apple ID's purchases.
The collector asks: Получить, Получить для всех, Пропустить, Пропустить все.
Setting "Нет лицензии на Apple ID: получать игру" (console `--get-license
ask|always|never`).

**Apple Arcade** needs an active subscription. One game refused entirely
doesn't prove its absence, so such games are decided at the end of the run:
if another Arcade game served a version (in this run, earlier for this
profile, or in the catalog), they are recorded as `lost`; otherwise nothing
is recorded and the run exits with code 3.

**Master password.** The profiles, the saved token and the web server's
secrets in `~/.ipatool` can be encrypted (the project's `vault.py`, shared
with the server). The first start offers it; Settings turn it on, off or
change it, and turning it off, changing it or showing the saved token asks
for it again. The console asks in the terminal or takes
`IPATOOL_MASTER_PASSWORD`. `IPATOOL_NO_VAULT_OFFER=1` skips the offer.

## Web server side

Public catalog repository: `python app.py ... --catalog-repo you/ipa-catalog`
(no token), or `catalog.json` next to `app.py`: `{"repo": "you/ipa-catalog"}`.
Private one: the read-only token in `IPATOOL_CATALOG_TOKEN`.

The catalog's versions then come first in the versions list, with their
status; for Arcade games its confirmed versions are tried first.
