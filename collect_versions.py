#!/usr/bin/env python3
"""Version collector, console version.

    python collect_versions.py --repo you/ipa-catalog --app 1098342019

Saved settings (~/.ipatool/collector/settings.json) are the defaults; the
write token comes from CATALOG_RW_TOKEN, --token-file or the token store.
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collector_core as core  # noqa: E402


class ConsolePrompts(core.Prompts):
    def _tty(self) -> bool:
        return bool(sys.stdin and sys.stdin.isatty())

    def ask_email(self):
        if not self._tty():
            raise core.SignInError("not signed in and no terminal: pass --email and run once interactively")
        return input("Apple ID: ")

    def ask_password(self, email):
        if not self._tty():
            raise core.SignInError(f"the session for {email} is missing or expired and there's no terminal to "
                                   "sign in - run the collector once interactively")
        return getpass.getpass(f"Password for {email}: ")

    def ask_license(self, label, arcade):
        if not self._tty():
            return "no"  # no one to ask: skipped (--get-license always gets it)
        what = "Apple Arcade game - free with the subscription" if arcade else "only free apps can be got"
        answer = input(f"{label}: no license on this Apple ID ({what}). Get it? "
                       "[y]es / [n]o / [a]ll from now on / [s]kip all: ").strip().lower()
        return {"y": "yes", "yes": "yes", "a": "all", "all": "all", "s": "none"}.get(answer, "no")

    def ask_code(self):
        if not self._tty():
            raise core.SignInError("two-factor code needed but no terminal")
        print("Apple asks for the two-factor code. No code on your devices? Then the password is most likely "
              "wrong (Apple answers both the same way) - press Enter to cancel and try again.")
        return input("Two-factor code: ")


def _unlock_vault() -> bool:
    """Master password (shared with the window and the web server): from
    IPATOOL_MASTER_PASSWORD or asked in the terminal; never decided yet ->
    offered once (interactive runs only)."""
    from ipatool_api.services import vault

    interactive = sys.stdin is not None and sys.stdin.isatty()
    state = vault.status()
    password = vault.password_from_environment()
    if state == "on":
        if password is None and not interactive:
            logging.error("the stored sign-ins are encrypted: set IPATOOL_MASTER_PASSWORD for runs without a terminal")
            return False
        for _ in range(1 if password else 3):
            try:
                vault.unlock(password or getpass.getpass("Master password: "))
                return True
            except vault.VaultError as exc:
                print(exc)
        logging.error("wrong master password")
        return False
    if state == "undecided" and interactive and password is None and not os.environ.get("IPATOOL_NO_VAULT_OFFER"):
        print("Sign-ins, Apple's cookies and the GitHub token are stored in ~/.ipatool. They can be encrypted\n"
              "with a master password (asked at every start, shared with the window and the web server).")
        if input("Encrypt them with a master password? [y/N] ").strip().lower() in ("y", "yes", "д", "да"):
            while True:
                first = getpass.getpass("New master password: ")
                weak = vault.check_password_strength(first)
                if weak:
                    print(f"Too weak ({weak}) - try again.")
                elif getpass.getpass("Repeat it: ") != first:
                    print("The two don't match - try again.")
                else:
                    break
            print(f"Encryption is on ({len(vault.enable(first))} file(s) encrypted).")
        else:
            vault.decline()
    return True


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    saved = core.load_settings()
    parser = argparse.ArgumentParser(description="Fill a private pyIPATool version catalog from your Apple account. "
                                                 "")
    parser.add_argument("--project", default=saved.project, help="pyIPATool project folder (or PYIPATOOL_DIR)")
    parser.add_argument("--repo", default=os.environ.get("CATALOG_REPO") or saved.repo, help="owner/name")
    parser.add_argument("--branch", default=saved.branch)
    parser.add_argument("--prefix", default=saved.prefix, help="folder in the repository (default: apps)")
    parser.add_argument("--token-file", help="file with the read/write token (default: CATALOG_RW_TOKEN or the saved one)")
    parser.add_argument("--app", action="append", default=[], help="app id or bundle id (repeatable)")
    parser.add_argument("--apps-file", help="file with one app id / bundle id per line (# comments)")
    parser.add_argument("--saved-apps", action="store_true", help="the app list saved in settings.json")
    parser.add_argument("--from-catalog", action="store_true", help="every app that already has a catalog file")
    parser.add_argument("--profile", default=None,
                        help="saved Apple session to use (one per account); without it the saved apps are "
                             "collected with the profiles assigned to them in the window")
    parser.add_argument("--email", default=saved.email, help="Apple ID")
    parser.add_argument("--sign-in", action="store_true", help="only sign in (and save the session), then exit")
    parser.add_argument("--proxy", default=saved.proxy, help="as the server: host:port or URL")
    parser.add_argument("--proxy-type", default=saved.proxy_type, choices=("http", "https", "socks5"))
    parser.add_argument("--proxy-user", default=saved.proxy_user)
    parser.add_argument("--delay", type=float, default=saved.delay, help="seconds between requests to Apple once it rate-limits or fails (0.5 s until then)")
    parser.add_argument("--probes", type=int, default=saved.probes, help="Arcade: older versions to try for the list")
    parser.add_argument("--refresh", action="store_true", default=saved.refresh, help="re-check versions recorded as ok")
    parser.add_argument("--recheck", action="store_true", default=saved.recheck, help="re-check all versions recorded as lost")
    parser.add_argument("--backfill", type=int, default=saved.backfill_per_run, metavar="N",
                        help="re-check up to N versions per run recorded by an older collector, for the details "
                             "it records now (default 300, 0 = never)")
    parser.add_argument("--recheck-after", type=int, default=saved.recheck_after_days, metavar="DAYS",
                        help="re-check lost versions last checked more than DAYS ago (default: 7, 0 = never)")
    parser.add_argument("--get-license", choices=("ask", "always", "never"),
                        default=core.LICENSE_MODES.get(saved.get_license, "ask"),
                        help="no license for an app on the Apple ID: get it (\"Get\"; free for Arcade games with the "
                             "subscription) - ask (default; skipped without a terminal), always or never")
    parser.add_argument("--include-community", action="store_true", default=saved.include_community,
                        help="also check ids only community catalogs know")
    parser.add_argument("--max-versions", type=int, default=saved.max_versions, help="check at most N versions per app")
    parser.add_argument("--dry-run", action="store_true", help="don't write the repository; save JSON files locally")
    parser.add_argument("--output-dir", default=saved.output_dir, help="where --dry-run writes")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    # --profile given: everything with that profile; otherwise each saved app with its own.
    per_app_profiles = not args.profile
    app_profiles = dict(saved.app_profiles) if per_app_profiles else {}
    args.profile = args.profile or saved.profile

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(message)s",
                        datefmt="%H:%M:%S")
    # The server code's INFO lines (ent/download, catalog API, rate limits) stay
    # visible: they tell why Apple refused a version list.
    logging.getLogger("ipatool_api").setLevel(logging.DEBUG if args.verbose else logging.INFO)

    settings = core.Settings(
        project=args.project, repo=args.repo or "", branch=args.branch, prefix=args.prefix, profile=args.profile,
        email=args.email or "", proxy=args.proxy or "", proxy_type=args.proxy_type, proxy_user=args.proxy_user or "",
        delay=args.delay, probes=args.probes, max_versions=args.max_versions, refresh=args.refresh,
        recheck=args.recheck, recheck_after_days=args.recheck_after, backfill_per_run=args.backfill, include_community=args.include_community, dry_run=args.dry_run,
        get_license=args.get_license,
        output_dir=args.output_dir or "",
        app_profiles=app_profiles,
    )
    try:
        core.import_project(settings.project)
    except core.SignInError as exc:
        logging.error("%s", exc)
        return core.EXIT_CONFIG

    if not _unlock_vault():
        return core.EXIT_AUTH

    token = os.environ.get("CATALOG_RW_TOKEN", "").strip()
    if args.token_file:
        token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        token = core.load_token()
    if settings.proxy and settings.proxy_user and not os.environ.get("IPATOOL_PROXY_PASSWORD"):
        os.environ["IPATOOL_PROXY_PASSWORD"] = getpass.getpass(f"Password for proxy user {settings.proxy_user}: ")

    collector = core.Collector(settings, token, ConsolePrompts())
    try:
        if args.sign_in:
            settings.dry_run = True  # no repository needed just to sign in
        collector.setup()
        account = collector.session.login() if args.sign_in else collector.session.account()
        logging.info("signed in as %s (profile %s)", account.email, settings.profile)
        if args.sign_in:
            return core.EXIT_OK
    except core.SignInError as exc:
        logging.error("%s", exc)
        return core.EXIT_AUTH
    except Exception as exc:  # noqa: BLE001
        logging.error("%s", exc)
        return core.EXIT_CONFIG

    apps = list(args.app)
    if args.apps_file:
        for line in Path(args.apps_file).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                apps.append(line)
    if args.saved_apps:
        listed = None
        if saved.sync_apps and saved.repo and token:
            # The list kept in the repository (as the window does).
            try:
                items = core.read_repo_app_list(saved, token)
                listed = [item[0] for item in items] if items is not None else None
                for spec, _name, profile in (items or []) if per_app_profiles else []:
                    if profile:
                        settings.app_profiles[spec] = profile
                if listed is not None:
                    logging.info("app list from %s:%s (%d)", saved.repo, saved.apps_path, len(listed))
            except Exception as exc:  # noqa: BLE001
                logging.warning("app list not read from the repository (%s) - using the local one", exc)
        apps += [a for a in (listed if listed is not None else saved.apps) if a not in apps]
    if args.from_catalog:
        apps += [a for a in collector.catalog_apps() if a not in apps]
    if not apps:
        parser.error("no apps given (--app / --apps-file / --saved-apps / --from-catalog)")
    try:
        return core.run_profiles(settings, token, lambda _email: ConsolePrompts(), apps)
    except KeyboardInterrupt:
        logging.error("interrupted")
        return core.EXIT_PARTIAL


if __name__ == "__main__":
    sys.exit(main())
