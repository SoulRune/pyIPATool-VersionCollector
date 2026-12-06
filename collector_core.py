"""Version collector core, shared by the console and the GUI.

Uses pyIPATool's own code to sign in and ask Apple for every version of the
given apps, and records them in the catalog repository (``apps/<appId>.json``,
format in ipatool_api/services/catalog.py). Versions Apple refuses are "lost",
versions that couldn't be checked are "unknown". Arcade games need an active
Arcade subscription on the account.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import os
import sys
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("collector")

EXIT_OK, EXIT_CONFIG, EXIT_NO_SUBSCRIPTION, EXIT_AUTH, EXIT_PARTIAL = 0, 2, 3, 4, 5


class NoSubscriptionError(RuntimeError):
    pass


class NoLicenseError(RuntimeError):
    """No license for the app on this Apple ID and it wasn't got."""


class Stopped(RuntimeError):
    pass


class SignInError(RuntimeError):
    pass


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def import_project(project: Optional[str]) -> str:
    here = Path(__file__).resolve().parent
    candidates = [project, os.environ.get("PYIPATOOL_DIR"), str(here.parent),
                  str(here.parent / "pyIPATool-WebUI"), str(here.parent / "pyIPATool-WebUI-AuthFix")]
    for candidate in candidates:
        if candidate and (Path(candidate) / "ipatool_api" / "__init__.py").exists():
            path = str(Path(candidate).resolve())
            if path not in sys.path:
                sys.path.insert(0, path)
            return path
    raise SignInError("pyIPATool project not found: choose its folder (or set PYIPATOOL_DIR)")


# ---------------------------------------------------------------------------
# Settings (no secrets) and the token store
# ---------------------------------------------------------------------------


@dataclass
class Settings:
    project: str = ""
    repo: str = ""
    branch: str = "main"
    prefix: str = "apps"
    profile: str = "default"
    email: str = ""
    proxy: str = ""
    proxy_type: str = "http"
    proxy_user: str = ""
    delay: float = 1.5
    probes: int = 30
    max_versions: int = 0
    refresh: bool = False
    recheck: bool = False
    recheck_after_days: int = 7
    # Versions recorded by an older collector (fewer details, see DETAILS)
    # re-checked per run, newest first; 0 = never.
    backfill_per_run: int = 300
    include_community: bool = False
    dry_run: bool = False
    output_dir: str = ""
    apps: List[str] = field(default_factory=list)
    # spec -> profile that collects it; apps without one use the current profile.
    app_profiles: Dict[str, str] = field(default_factory=dict)
    # The app list also kept in the catalog repository (to share it between
    # computers), at this path - outside the catalog folder.
    sync_apps: bool = False
    apps_path: str = "collector/apps.json"
    # Apple says the Apple ID has no license for the app (error 9610): get it
    # ("Get" in the App Store - free for Arcade games with the subscription)?
    get_license: str = "спрашивать"  # спрашивать / всегда / никогда (ask / always / never)
    # Window theme (the GUI): системная / светлая / тёмная (system / light / dark).
    theme: str = "системная"


def settings_path() -> Path:
    return Path.home() / ".ipatool" / "collector" / "settings.json"


# ---------------------------------------------------------------------------
# Profiles: one saved Apple sign-in each (~/.ipatool/collector/profiles/<name>)
# ---------------------------------------------------------------------------


def clean_profile_name(name: str) -> str:
    """As Session does: letters, digits, '-', '_' and '.' only."""
    return "".join(ch for ch in (name or "") if ch.isalnum() or ch in "-_.").strip(".") or ""


def profiles_dir() -> Path:
    return Path.home() / ".ipatool" / "collector" / "profiles"


def profile_email(name: str) -> str:
    """Apple ID of the profile's saved sign-in ("" if none or unreadable)."""
    try:
        from ipatool_api.services.keychain import FileKeychain

        data = FileKeychain(str(profiles_dir() / name / "keychain.json")).get("account")
        return str(json.loads(data.decode("utf-8")).get("email") or "")
    except Exception:  # noqa: BLE001 - no sign-in, other machine, project not loaded
        return ""


def list_profiles() -> List[str]:
    base = profiles_dir()
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and clean_profile_name(p.name) == p.name)


# The app list in the repository says which account collects an app by a tag,
# not by the profile name or the Apple ID: a slow hash of the profile's Apple ID
# (of its name if it has never signed in). Another computer maps the tag to its
# own profile with the same Apple ID. A tag no profile here matches is kept as
# "?<tag>" (shown as another computer's account, not collected here).
UNKNOWN_PROFILE = "?"
_tags: Dict[str, str] = {}


def profile_tag(profile: str) -> str:
    if profile.startswith(UNKNOWN_PROFILE):
        return profile[1:]
    email = profile_email(profile).strip().lower()
    basis = f"email:{email}" if email else f"name:{profile}"
    if basis not in _tags:
        _tags[basis] = hashlib.pbkdf2_hmac("sha256", basis.encode("utf-8"), b"pyIPATool collector account",
                                           100_000).hex()[:12]
    return _tags[basis]


def profile_for_tag(tag: str) -> str:
    """The local profile behind a tag, "?<tag>" if none, "" for no tag."""
    tag = "".join(ch for ch in tag if ch in "0123456789abcdef")[:12]
    if not tag:
        return ""
    for profile in list_profiles():
        if profile_tag(profile) == tag:
            return profile
    return UNKNOWN_PROFILE + tag


def delete_profile(name: str) -> None:
    """Forget a profile: its saved sign-in, Apple's cookies and device GUID."""
    import shutil

    name = clean_profile_name(name)
    if name:
        shutil.rmtree(profiles_dir() / name, ignore_errors=True)


def load_settings() -> Settings:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        known = {k: v for k, v in data.items() if k in Settings.__dataclass_fields__}
        return Settings(**known)
    except (OSError, ValueError, TypeError):
        return Settings()


def save_settings(settings: Settings) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2, ensure_ascii=False), encoding="utf-8")


def save_app_list(apps: List[str], profiles: Optional[Dict[str, str]] = None) -> None:
    """Write just the app list (and the apps' profiles) into settings.json."""
    settings = load_settings()
    settings.apps = list(apps)
    if profiles is not None:
        settings.app_profiles = {spec: profiles[spec] for spec in apps if profiles.get(spec)}
    save_settings(settings)


def _list_repo(settings: Settings, token: str):
    import_project(settings.project)
    from ipatool_api.services import catalog

    if not settings.repo or not token:
        raise RuntimeError("для списка в репозитории нужны репозиторий и токен")
    return catalog, catalog.GitHubCatalog(settings.repo, token, settings.branch, settings.prefix)


def read_repo_app_list(settings: Settings, token: str) -> Optional[List[Tuple[str, str, str]]]:
    """[(spec, name, profile)] from the repository's app list file, None if it has none."""
    _catalog, repo = _list_repo(settings, token)
    document, _sha = repo.read_path(settings.apps_path)
    if document is None:
        return None
    items = document.get("apps") if isinstance(document, dict) else document
    out: List[Tuple[str, str, str]] = []
    for item in items or []:
        if isinstance(item, dict):
            spec, name = str(item.get("spec") or item.get("id") or "").strip(), str(item.get("name") or "")
            profile = profile_for_tag(str(item.get("account") or ""))
        else:
            spec, name, profile = str(item).strip(), "", ""
        if spec and spec not in [entry[0] for entry in out]:
            out.append((spec, name, profile))
    return out


def write_repo_app_list(settings: Settings, token: str, apps: List[str], names: Dict[str, str],
                        profiles: Optional[Dict[str, str]] = None) -> None:
    """Replace the repository's app list with this one (the list is yours to
    edit: the last write wins, a concurrent change is overwritten)."""
    catalog_module, repo = _list_repo(settings, token)
    profiles = profiles or {}
    document = {"apps": [{"spec": spec, **({"name": names[spec]} if names.get(spec) else {}),
                          **({"account": profile_tag(profiles[spec])} if profiles.get(spec) else {})}
                         for spec in apps],
                "updatedAt": now()}
    message = f"app list: {len(apps)} app{'s' if len(apps) != 1 else ''}"
    _old, sha = repo.read_path(settings.apps_path)
    try:
        repo.write_path(settings.apps_path, document, sha, message)
    except catalog_module.CatalogError as exc:
        if str(exc) != "conflict":
            raise
        _old, sha = repo.read_path(settings.apps_path)
        repo.write_path(settings.apps_path, document, sha, message)


def _secret_store():
    """The project's keychain file (Windows: DPAPI-encrypted; elsewhere
    owner-only permissions)."""
    from ipatool_api.services.keychain import FileKeychain

    path = Path.home() / ".ipatool" / "collector" / "secrets.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return FileKeychain(str(path))


def load_token() -> str:
    try:
        return _secret_store().get("catalog_rw_token").decode("utf-8")
    except Exception:  # noqa: BLE001 - nothing saved / other user
        return ""


def save_token(token: str) -> None:
    store = _secret_store()
    if token:
        store.set("catalog_rw_token", token.encode("utf-8"))
    else:
        try:
            store.remove("catalog_rw_token")
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# Apple session
# ---------------------------------------------------------------------------


class Prompts:
    """How the collector asks the user for things (console or GUI)."""

    def ask_email(self) -> Optional[str]:
        raise NotImplementedError

    def ask_password(self, email: str) -> Optional[str]:
        raise NotImplementedError

    def ask_code(self) -> Optional[str]:
        raise NotImplementedError

    def ask_license(self, label: str, arcade: bool) -> str:
        """Apple: no license for this app on the Apple ID. "yes" / "all"
        (get this one / every one this run) or "no" / "none"."""
        return "no"


LICENSE_MODES = {"ask": "ask", "спрашивать": "ask", "always": "always", "всегда": "always",
                 "never": "never", "никогда": "never"}


class Session:
    def __init__(self, profile: str, email: Optional[str], prompts: Prompts, verify=True) -> None:
        from ipatool_api.services.appstore import AppStoreConfig, AppStoreService
        from ipatool_api.services.cookie_store import CookieStore
        from ipatool_api.services.keychain import FileKeychain
        from ipatool_api.services.machine import Machine
        from ipatool_api.services.state import LocalState

        profile = "".join(ch for ch in (profile or "default") if ch.isalnum() or ch in "-_.") or "default"
        machine = Machine()
        base = Path(machine.config_path("collector", "profiles", profile, "x")).parent
        base.mkdir(parents=True, exist_ok=True)
        self.base = base  # profile folder (session files, Arcade reference)
        self.state = LocalState(FileKeychain(str(base / "keychain.json")), CookieStore(str(base / "cookies.lwp")), machine)
        self.service = AppStoreService(AppStoreConfig(state=self.state, machine=machine, verify=verify))
        self.email = (email or "").strip()
        self.profile = profile
        self.prompts = prompts

    def signed_in(self):
        """The saved account, or None."""
        from ipatool_api.services.errors import AppStoreError

        try:
            account = self.service.account_info()
        except AppStoreError:
            return None
        if self.email and account.email.lower() != self.email.lower():
            return None
        if self._signin_user_agent() != self._current_user_agent():
            # The token is tied to the User-Agent that signed in; another one
            # gets 401 / "Subscription Required", so sign in again.
            logger.warning("the saved sign-in of profile %s was made with another User-Agent - sign in again",
                           self.profile)
            return None
        return account

    # -- which User-Agent the saved sign-in was made with -------------------

    def _marker(self) -> Path:
        return Path(self.base) / "signin_user_agent.txt"

    @staticmethod
    def _current_user_agent() -> str:
        from ipatool_api.services import constants

        return constants.DEFAULT_USER_AGENT

    def _signin_user_agent(self) -> str:
        try:
            return self._marker().read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def account(self):
        return self.signed_in() or self.login()

    def login(self):
        from ipatool_api.services.errors import AppStoreError, AuthCodeRequiredError

        email = self.email or (self.prompts.ask_email() or "").strip()
        if not email:
            raise SignInError("no Apple ID given")
        password = self.prompts.ask_password(email)
        if not password:
            raise SignInError("sign-in cancelled")
        try:
            account = self.service.login(email, password)
        except AuthCodeRequiredError:
            code = (self.prompts.ask_code() or "").strip()
            if not code:
                raise SignInError("sign-in cancelled (no two-factor code)")
            try:
                account = self.service.login(email, password, code)
            except AppStoreError as exc:
                raise SignInError(f"sign-in failed: {exc}") from exc
        except AppStoreError as exc:
            raise SignInError(f"sign-in failed: {exc}") from exc
        self.email = account.email
        self._record_user_agent()
        return account

    def relogin(self):
        """Expired session: sign in again with the saved password (as the web
        server and ipatool do); ask only if that isn't possible."""
        from ipatool_api.services.errors import AppStoreError, AuthCodeRequiredError

        try:
            current = self.service.account_info()
        except AppStoreError:
            current = None
        if current and current.password and (not self.email or current.email.lower() == self.email.lower()):
            logger.info("Apple session expired - signing in again automatically")
            try:
                account = self.service.login(current.email, current.password, rotate_session=False)
                self.email = account.email
                self._record_user_agent()
                return account
            except AuthCodeRequiredError:
                logger.warning("Apple asks for a two-factor code to sign in again - asking")
            except AppStoreError as exc:
                logger.warning("automatic sign-in failed (%s) - asking for the password", str(exc)[:160])
        else:
            logger.warning("Apple session expired - signing in again (no saved password)")
        return self.login()

    def _record_user_agent(self) -> None:
        try:
            self._marker().write_text(self._current_user_agent(), encoding="utf-8")
        except OSError as exc:
            logger.debug("sign-in User-Agent not recorded: %s", exc)

    def sign_out(self) -> None:
        try:
            self._marker().unlink()
        except OSError:
            pass
        try:
            self.service.revoke()
        except Exception:  # noqa: BLE001
            self.state.clear()


# ---------------------------------------------------------------------------
# Collecting
# ---------------------------------------------------------------------------


def search_apps(term: str, country: str = "us", limit: int = 15) -> List[dict]:
    import requests

    data = requests.get("https://itunes.apple.com/search",
                        params={"term": term, "country": country, "entity": "software", "limit": limit},
                        timeout=20).json()
    return [{"id": r.get("trackId"), "name": r.get("trackName"), "bundleId": r.get("bundleId"),
             "price": r.get("formattedPrice")} for r in data.get("results") or []]


def app_names_path() -> Path:
    return Path.home() / ".ipatool" / "collector" / "app_names.json"


def load_app_names() -> Dict[str, str]:
    """Saved app names for the app list: spec (app id / bundle id) -> name."""
    try:
        data = json.loads(app_names_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items() if v} if isinstance(data, dict) else {}


def save_app_names(names: Dict[str, str]) -> None:
    path = app_names_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(names, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.debug("couldn't save app names: %s", exc)


_file_lock = threading.Lock()  # app_names.json, check_stamps.json


def remember_app_names(names: Dict[str, str]) -> None:
    """Add names (spec -> name) to the saved ones."""
    names = {str(k): str(v) for k, v in names.items() if k and v}
    if not names:
        return
    with _file_lock:
        saved = load_app_names()
        if all(saved.get(k) == v for k, v in names.items()):
            return
        saved.update(names)
        save_app_names(saved)


def lookup_app_names(specs: List[str], countries=("us", "ru", "gb")) -> Dict[str, str]:
    """Names for app ids / bundle ids from Apple's public lookup, a batch per
    request; tried in a few storefronts for apps missing from one of them."""
    import requests

    ids = [s for s in specs if s.isdigit()]
    bundles = [s for s in specs if s and not s.isdigit()]
    found: Dict[str, str] = {}
    for country in countries:
        for key, values in (("id", [i for i in ids if i not in found]),
                            ("bundleId", [b for b in bundles if b not in found])):
            for start in range(0, len(values), 150):
                chunk = values[start:start + 150]
                if not chunk:
                    continue
                try:
                    data = requests.get("https://itunes.apple.com/lookup",
                                        params={key: ",".join(chunk), "country": country, "entity": "software"},
                                        timeout=20).json()
                except (ValueError, OSError) as exc:
                    logger.debug("app name lookup failed: %s", exc)
                    continue
                for item in data.get("results") or []:
                    name = item.get("trackName")
                    if not name:
                        continue
                    if str(item.get("trackId")) in chunk:
                        found[str(item.get("trackId"))] = name
                    if item.get("bundleId") in chunk:
                        found[item["bundleId"]] = name
        if len(found) == len(set(ids + bundles)):
            break
    return found


def app_store_url(spec: str, country: str = "us") -> str:
    """App Store page of an app id or bundle id ("" if Apple doesn't know it)."""
    import requests

    spec = (spec or "").strip()
    app_id = spec if spec.isdigit() else ""
    if spec and not app_id:
        for region in dict.fromkeys((country, "us")):
            try:
                data = requests.get("https://itunes.apple.com/lookup",
                                    params={"bundleId": spec, "country": region, "entity": "software"},
                                    timeout=20).json()
            except (ValueError, OSError) as exc:
                logger.debug("app id lookup failed: %s", exc)
                continue
            found = next((r for r in data.get("results") or [] if r.get("trackId")), None)
            if found:
                app_id = str(found["trackId"])
                break
    return f"https://apps.apple.com/{country}/app/id{app_id}" if app_id else ""


FAST_DELAY = 0.5  # seconds between Apple requests while Apple answers normally
# What an ok check records about a version, as a number written into it
# ("details"); raised when the collector starts recording something new, so
# that older records get it a few hundred per run (backfill_per_run) instead
# of a full re-check. A version without the number counts as 1.
DETAILS = 1


def _outdated(info: dict) -> bool:
    try:
        return info.get("status") == "ok" and int(info.get("details") or 1) < DETAILS
    except (TypeError, ValueError):
        return True


def _is_strain(exc) -> bool:
    """Rate limiting, a server error or a dropped connection - not Apple's
    answer about a version (a refusal is normal and needs no slowing down)."""
    import requests

    text = str(exc)
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    return "429" in text or "HTTP 50" in text or "rate" in text.lower() and "limit" in text.lower()


def download_catalog(repo) -> Dict[int, tuple]:
    """Every catalog file of a GitHubCatalog in one download (the branch as a
    tarball): app id -> (document, blob sha), sha as the contents API gives it."""
    import io
    import tarfile

    response = repo._session.get(f"https://api.github.com/repos/{repo.repo}/tarball/{repo.branch}",
                                 timeout=120, verify=getattr(repo, "_verify", True))
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}")
    prefix = f"/{repo.prefix.strip('/')}/"
    files: Dict[int, tuple] = {}
    with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
        for member in archive:
            name = "/" + member.name.split("/", 1)[-1]  # without the top folder
            if not member.isfile() or not name.startswith(prefix) or not name.endswith(".json"):
                continue
            stem = name[len(prefix):-5]
            if not stem.isdigit():
                continue
            raw = archive.extractfile(member).read()
            sha = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
            try:
                files[int(stem)] = (json.loads(raw), sha)
            except ValueError:
                continue
    return files


def commit_files(repo, files: Dict[str, str], message: str) -> bool:
    """Several files of a GitHubCatalog's repository in one commit (git data
    API). False if the branch moved meanwhile (read again and retry)."""
    session, api = repo._session, f"https://api.github.com/repos/{repo.repo}/git"
    verify = getattr(repo, "_verify", True)

    def call(method: str, path: str, **kwargs):
        response = session.request(method, f"{api}/{path}", timeout=30, verify=verify, **kwargs)
        if response.status_code == 422 and method == "PATCH":
            return None  # not a fast-forward
        if response.status_code >= 300:
            raise RuntimeError(f"GitHub {method} {path}: HTTP {response.status_code} {response.text[:200]}")
        return response.json()

    head = call("GET", f"ref/heads/{repo.branch}")["object"]["sha"]
    base_tree = call("GET", f"commits/{head}")["tree"]["sha"]
    tree = call("POST", "trees", json={"base_tree": base_tree, "tree": [
        {"path": path, "mode": "100644", "type": "blob", "content": content} for path, content in files.items()]})
    commit = call("POST", "commits", json={"message": message, "tree": tree["sha"], "parents": [head]})
    return call("PATCH", f"refs/heads/{repo.branch}", json={"sha": commit["sha"], "force": False}) is not None


def group_by_profile(apps: List[str], profiles: Dict[str, str], current: str) -> List[Tuple[str, List[str]]]:
    """[(profile, apps)] in list order; the current profile first."""
    groups: Dict[str, List[str]] = {}
    for spec in apps:
        groups.setdefault(profiles.get(spec) or current, []).append(spec)
    return sorted(groups.items(), key=lambda item: item[0] != current)


def run_profiles(settings: Settings, token: str, make_prompts: Callable[[str], "Prompts"], apps: List[str],
                 on_progress: Optional[Callable[[str, int, int], None]] = None,
                 on_collector: Optional[Callable[["Collector"], None]] = None,
                 on_account: Optional[Callable[[object], None]] = None) -> int:
    """Collect the apps, each with its profile (settings.app_profiles): one
    Collector per profile, switching between them. A profile that fails to
    sign in doesn't stop the others."""
    groups = group_by_profile(apps, settings.app_profiles, settings.profile)
    codes: List[int] = []
    unchanged: Dict[int, dict] = {}
    flusher: Optional[Collector] = None  # commits every profile's unchanged files at the end
    for profile, specs in groups:
        if profile.startswith(UNKNOWN_PROFILE):
            logger.warning("skipped (an account that has no profile on this computer): %s", ", ".join(specs))
            codes.append(EXIT_PARTIAL)
            continue
        email = settings.email if profile == settings.profile else profile_email(profile)
        if len(groups) > 1:
            logger.info("== profile %s%s: %d app%s", profile, f" ({email})" if email else "",
                        len(specs), "" if len(specs) == 1 else "s")
        collector = Collector(replace(settings, profile=profile, email=email), token, make_prompts(email), on_progress)
        collector.defer_unchanged = True
        if on_collector:
            on_collector(collector)
        try:
            collector.setup()
            account = collector.session.account()
            if on_account:
                on_account(account)
            code = collector.run(specs)
        except SignInError as exc:
            logger.error("profile %s: %s", profile, exc)
            code = EXIT_AUTH
        finally:
            unchanged.update(collector.unchanged)
            if collector.repo is not None:
                flusher = collector
        codes.append(code)
        if collector.stop_event.is_set():
            break
    if flusher is not None:
        flusher.unchanged = unchanged
        flusher.flush_unchanged()
    if len(set(codes)) == 1:
        return codes[0]
    return EXIT_PARTIAL  # different outcomes per profile: see the log


def store_states(specs: List[str], countries=("us",)) -> Dict[str, dict]:
    """Apple's public lookup for many apps at once (150 per request): spec ->
    its lookup entry (trackId, bundleId, trackName, version,
    currentVersionReleaseDate...). Apps it doesn't know are left out."""
    import requests

    found: Dict[str, dict] = {}
    for country in dict.fromkeys(countries):
        for key, values in (("id", [s for s in specs if s.isdigit() and s not in found]),
                            ("bundleId", [s for s in specs if s and not s.isdigit() and s not in found])):
            for start in range(0, len(values), 150):
                chunk = values[start:start + 150]
                try:
                    data = requests.get("https://itunes.apple.com/lookup",
                                        params={key: ",".join(chunk), "country": country, "entity": "software"},
                                        timeout=30).json()
                except (ValueError, OSError) as exc:
                    logger.info("App Store lookup failed (%s) - apps checked one by one", str(exc)[:100])
                    continue
                for item in data.get("results") or []:
                    if not item.get("trackId"):
                        continue
                    for spec in (str(item["trackId"]), str(item.get("bundleId") or "")):
                        if spec in chunk:
                            found[spec] = item
    return found


def _store_state(item: Optional[dict]) -> Optional[Dict[str, str]]:
    """What tells that an app got a new version: its App Store version and date."""
    if not item or not item.get("version"):
        return None
    return {"version": str(item["version"]), "date": str(item.get("currentVersionReleaseDate") or "")}


def resolve_app(service, account, spec: str, item: Optional[dict] = None):
    from ipatool_api.services.errors import AppStoreError
    from ipatool_api.services.models import App

    spec = spec.split("#", 1)[0].strip().split()[0] if spec.strip() else ""
    if item:
        return App.from_dict(item)  # from the run's batch lookup
    if spec.isdigit():
        app = App(id=int(spec))
        try:
            import requests

            country = service._country_code_from_storefront(account.store_front).lower()
            data = requests.get("https://itunes.apple.com/lookup", params={"id": spec, "country": country},
                                timeout=20).json()
            item = next(iter(data.get("results") or []), None)
            if item:
                app = App.from_dict(item)
        except (ValueError, OSError) as exc:  # details are optional
            logger.debug("lookup of %s failed: %s", spec, exc)
        return app
    try:
        return service.lookup(account, spec)
    except AppStoreError as exc:
        raise RuntimeError(f"{spec}: {exc}") from exc


# What a check changes without changing what the catalog says.
_VOLATILE_DOCUMENT = ("updatedAt",)
_VOLATILE_VERSION = ("checkedAt", "error", "lastError", "lastErrorAt")


def _content(document: dict) -> str:
    """The catalog file without check times and error wording, to tell
    whether a run changed anything worth a commit."""
    data = {k: v for k, v in document.items() if k not in _VOLATILE_DOCUMENT}
    data["versions"] = {vid: {k: v for k, v in (info or {}).items() if k not in _VOLATILE_VERSION}
                        for vid, info in (document.get("versions") or {}).items()}
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def check_stamps_path() -> Path:
    return Path.home() / ".ipatool" / "collector" / "check_stamps.json"


def load_check_stamps() -> Dict[str, Dict[str, str]]:
    """app id -> {version id: last check} for checks that weren't committed."""
    try:
        data = json.loads(check_stamps_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_check_stamps(data: Dict[str, Dict[str, str]]) -> None:
    path = check_stamps_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.debug("check times not saved: %s", exc)


def remember_check_stamps(app_id, document: dict) -> None:
    with _file_lock:
        data = load_check_stamps()
        mine = data.setdefault(str(app_id), {})
        for vid, info in (document.get("versions") or {}).items():
            if (info or {}).get("checkedAt"):
                mine[str(vid)] = str(info["checkedAt"])
        _write_check_stamps(data)


def forget_check_stamps(app_id) -> None:
    with _file_lock:
        data = load_check_stamps()
        if data.pop(str(app_id), None) is not None:
            _write_check_stamps(data)


def _older_than(stamp, days: int) -> bool:
    """Is an ISO timestamp (or a missing one) older than ``days``?"""
    if not stamp:
        return True
    try:
        when = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    return _dt.datetime.now(_dt.timezone.utc) - when > _dt.timedelta(days=days)


def _is_refusal(exc) -> bool:
    """Apple's definite "won't serve this version" answer. Answers from the
    legacy endpoints after ent/download failed (``not_checked``) don't count."""
    from ipatool_api.services.errors import ArcadeNotSupportedError, VersionNotServedError

    if getattr(exc, "not_checked", ""):
        return False
    if isinstance(exc, (ArcadeNotSupportedError, VersionNotServedError)):
        return True
    text = str(exc).lower()
    return "subscription required" in text or "not for sale" in text or "no longer available" in text


def _status_totals(document: dict) -> Dict[str, int]:
    """How many of the document's versions are ok / lost / unknown (a missing
    or other status counts as unknown)."""
    totals = {"ok": 0, "lost": 0, "unknown": 0}
    for info in (document.get("versions") or {}).values():
        status = str((info or {}).get("status") or "unknown")
        totals[status if status in totals else "unknown"] += 1
    return totals


def _details(metadata) -> Dict[str, str]:
    """Extra details for the catalog, as the web UI shows them; empty values left out."""
    fields = {
        "releaseDateDisplay": "release_date_display",
        # The App Store's label, given only for the version it sells at the time
        # of the check - so each version keeps the label from its own time.
        "storeLabel": "store_version",
        "minimumOs": "minimum_os",
        "minimumOsName": "minimum_os_name",
        "artist": "artist_name",
        "genre": "genre",
        "ageRating": "age_rating",
        "copyright": "copyright_info",
    }
    out = {}
    for key, attr in fields.items():
        value = str(getattr(metadata, attr, "") or "").strip()
        if value and value not in ("N/A", "Unknown"):
            out[key] = value
    return out


def _is_license_required(exc) -> bool:
    """Apple: the Apple ID has no license for the app (9610 / license not found)."""
    from ipatool_api.services.errors import LicenseRequiredError

    if isinstance(exc, LicenseRequiredError):
        return True
    text = str(exc).lower()
    return "license required" in text or "9610" in text or "license not found" in text


def _is_subscription_refusal(exc) -> bool:
    from ipatool_api.services.errors import ArcadeNotSupportedError

    text = str(exc).lower()
    return isinstance(exc, ArcadeNotSupportedError) or "subscription required" in text or "ocelotnotsubscribed" in text


class Collector:
    def __init__(self, settings: Settings, token: str, prompts: Prompts,
                 on_progress: Optional[Callable[[str, int, int], None]] = None) -> None:
        self.settings = settings
        self.token = token
        self.prompts = prompts
        self.on_progress = on_progress or (lambda label, done, total: None)
        self.stop_event = threading.Event()
        self.session: Optional[Session] = None
        self.repo = None
        # Arcade games refusing everything are held until the end of the run:
        # recorded as lost if another Arcade game proved the subscription,
        # otherwise reported as a subscription error.
        self.arcade_confirmed = False
        self.held: List[tuple] = []  # (label, app_id, document, sha, counts)
        self._license_all: Optional[str] = None  # "all" / "none": the answer for the rest of the run
        self._fresh_account = None  # the account from a re-login during the run (see _call)
        self._originals: Dict[int, Optional[str]] = {}  # app id -> the file as read (see _save)
        # Files whose run changed only check times: one common commit at the
        # end of the run (flush_unchanged); run_profiles collects them over profiles.
        self.unchanged: Dict[int, dict] = {}
        self.defer_unchanged = False
        self._lookup: Dict[str, dict] = {}  # spec -> App Store lookup entry (store_states)
        self._files: Dict[int, tuple] = {}  # app id -> (document, sha): the catalog read in one go
        # Pause between Apple requests: short while Apple answers normally,
        # the full --delay after it rate-limits or fails (see _call).
        self._pace = min(self.settings.delay, FAST_DELAY)
        self._backfill_left = max(0, int(self.settings.backfill_per_run or 0))  # for the whole run

    # -- setup -------------------------------------------------------------

    def setup(self) -> None:
        import_project(self.settings.project)
        from ipatool_api.services import catalog as catalog_module
        from ipatool_api.services import netconfig

        self.catalog = catalog_module
        if self.settings.proxy:
            password = netconfig.resolve_password(None)
            netconfig.configure(netconfig.build_proxy_url(
                self.settings.proxy, self.settings.proxy_type, self.settings.proxy_user or None, password))
        if not self.settings.dry_run:
            if not self.settings.repo:
                raise SignInError("no catalog repository given (owner/name)")
            self.repo = catalog_module.GitHubCatalog(self.settings.repo, self.token, self.settings.branch,
                                                     self.settings.prefix)
            ok, message = self.repo.check()
            if not ok:
                raise SignInError(f"catalog repository: {message}")
        self.session = Session(self.settings.profile, self.settings.email, self.prompts)

    def stop(self) -> None:
        self.stop_event.set()

    def _check_stop(self) -> None:
        if self.stop_event.is_set():
            raise Stopped("stopped")

    # -- Apple calls ---------------------------------------------------------

    def _call(self, function, *args, **kwargs):
        """One Apple request with pacing, a wait after rate limiting and a
        re-login when the token expired."""
        from ipatool_api.services.errors import PasswordTokenExpiredError

        from ipatool_api.services.models import Account

        for attempt in range(3):
            self._check_stop()
            self.stop_event.wait(self._pace)
            self._check_stop()
            # After a re-login use the new account, not the caller's stale one.
            if self._fresh_account is not None:
                args = tuple(self._fresh_account if isinstance(a, Account) else a for a in args)
            try:
                return function(*args, **kwargs)
            except PasswordTokenExpiredError:
                if attempt:
                    raise
                self._fresh_account = self.session.relogin()
            except Exception as exc:  # noqa: BLE001
                if _is_strain(exc):
                    self.slow_down()
                if "429" in str(exc) and attempt < 2:
                    logger.warning("Apple is rate-limiting - waiting 60 s")
                    self.stop_event.wait(60)
                    continue
                raise
        raise RuntimeError("unreachable")

    def slow_down(self) -> None:
        """Apple rate-limited or failed a request: the full --delay from now on."""
        if self._pace < self.settings.delay:
            self._pace = self.settings.delay
            logger.info("Apple answered with an error - pausing %.1f s between requests from now on",
                        self._pace)

    # -- license ("Get") -----------------------------------------------------------

    def _get_license(self, service, account, app, label: str, arcade: bool) -> None:
        """Apple has no license for the app on this Apple ID: get it, as
        "Get" in the App Store (free; for Arcade games only with an active
        subscription - Apple refuses it otherwise), or raise NoLicenseError."""
        from ipatool_api.services.errors import AppStoreError, SubscriptionRequiredError

        mode = LICENSE_MODES.get(str(self.settings.get_license or "").strip().lower(), "ask")
        if mode == "never" or self._license_all == "none":
            raise NoLicenseError(f"{label}: no license on this Apple ID (getting it is turned off) - "
                                 "get the app once (\"Get\" in the App Store or on the web server)")
        if mode == "ask" and self._license_all != "all":
            answer = self.prompts.ask_license(label, arcade)
            if answer in ("all", "none"):
                self._license_all = answer
            if answer in ("no", "none"):
                raise NoLicenseError(f"{label}: no license on this Apple ID - skipped")
        logger.info("  %s: no license on this Apple ID - getting it%s", label, " (Apple Arcade)" if arcade else "")
        try:
            self._call(service.purchase, account, app)
        except SubscriptionRequiredError as exc:
            raise NoSubscriptionError(f"Apple refused to get {label}: {exc}") from exc
        except AppStoreError as exc:
            if "subscription" in str(exc).lower():
                raise NoSubscriptionError(f"Apple refused to get {label}: {exc}") from exc
            raise NoLicenseError(f"{label}: couldn't get it: {str(exc)[:160]}") from exc
        logger.info("  %s: got it", label)

    # -- one app ---------------------------------------------------------------

    def collect_app(self, spec: str) -> Dict[str, int]:
        from ipatool_api.services.errors import AppStoreError, PasswordTokenExpiredError

        catalog_module = self.catalog
        settings = self.settings
        service = self.session.service
        account = self.session.account()
        item = self._lookup.get(spec.split("#", 1)[0].strip())
        app = resolve_app(service, account, spec, item) if item else resolve_app(service, account, spec)
        label = f"{app.name or spec} ({app.id})"
        logger.info("== %s, %s", label, app.bundle_id or "?")

        if int(app.id) in self._files:
            document, sha = self._files.pop(int(app.id))
        else:
            document, sha = self.repo.read(app.id) if self.repo else (None, None)
        if document is None and settings.dry_run:
            local = Path(settings.output_dir or ".") / f"{app.id}.json"
            if local.exists():
                document = json.loads(local.read_text(encoding="utf-8"))
        self._originals[int(app.id)] = _content(document) if document else None
        stamps = load_check_stamps().get(str(app.id), {})
        state = _store_state(item)
        if document and state and document.get("store") == state and self._nothing_due(document, stamps):
            # Same App Store version and date as at the last full check, nothing
            # left to re-check: no request to Apple; the time goes into the
            # run's common commit.
            logger.info("   unchanged in the App Store since the last check (%s) - skipped", state["version"])
            self._label_current(service, account, app, document)
            document["updatedAt"] = now()
            self._save(app.id, document, sha, {"ok": 0, "lost": 0, "unknown": 0})
            return {"ok": 0, "lost": 0, "unknown": 0, "skipped": len(document.get("versions") or {})}
        document = document or catalog_module.new_document(app.id)
        if state:
            document["store"] = state
        arcade = service.is_arcade(account, app)
        document.update({k: v for k, v in {"bundleId": app.bundle_id, "name": app.name, "arcade": arcade}.items() if v})
        if app.name:
            remember_app_names({str(app.id): app.name, **({app.bundle_id: app.name} if app.bundle_id else {})})

        # 1. Apple's own version list (Arcade: pinned to a version Apple answers).
        self.on_progress(f"{label}: version list", 0, 0)
        listed: Optional[List[str]] = None
        first_error = None
        force_check = set()  # checked even if the catalog already has a status
        try:
            try:
                output = self._call(service.list_versions, account, app)
            except AppStoreError as exc:
                if not _is_license_required(exc):
                    raise
                # No license on this Apple ID: older versions won't help - get
                # the app (if allowed) and ask again, or skip it.
                self._get_license(service, account, app, label, arcade)
                output = self._call(service.list_versions, account, app)
            listed = output.external_version_identifiers
            document["latestExternalVersionId"] = output.latest_external_version_id
        except (PasswordTokenExpiredError, Stopped, NoSubscriptionError, NoLicenseError):
            raise
        except AppStoreError as exc:
            first_error = exc
            if getattr(exc, "not_checked", ""):
                logger.info("version list not obtained - %s (fallback answered: %s)", exc.not_checked[:120],
                            str(exc)[:100])
            else:
                logger.info("version list refused for the current version: %s", str(exc)[:160])
        if listed is None:
            # Apple just refused the current version: don't pin the list to it,
            # but still check it below.
            latest = ""
            if arcade:
                latest = str(getattr(first_error, "latest_version_id", "") or "")
                if not latest:
                    try:
                        latest = str(self._call(service.arcade_latest_version_id, account, app) or "")
                    except (PasswordTokenExpiredError, Stopped):
                        raise
                    except Exception as exc:  # noqa: BLE001
                        logger.info("  current version id unknown: %s", str(exc)[:120])
            known = [vid for vid, info in catalog_module.sorted_versions(document) if info.get("status") == "ok"]
            known += [vid for vid, info in catalog_module.sorted_versions(document)
                      if vid not in known and info.get("status") != "lost"]
            lost = [vid for vid, info in catalog_module.sorted_versions(document) if info.get("status") == "lost"]
            try:
                community = [e.external_version_id for e in service.list_versions_community(app).entries]
            except AppStoreError:
                community = []
            candidates = known + sorted((c for c in community if c not in known and c not in lost and str(c).isdigit()),
                                        key=int, reverse=True) + lost  # lost last: Apple's answer can change
            if latest and any(str(c) == latest for c in candidates):
                candidates = [c for c in candidates if str(c) != latest]
                logger.info("  current version %s left out of the candidates (Apple just refused it)", latest)
            self._check_stop()
            tried = min(len([c for c in candidates if str(c).isdigit()]), settings.probes)
            logger.info("  known older versions to pin the version list to: %d (trying %d)", len(candidates), tried)
            found = (self._call(service.probe_arcade_versions, account, app, candidates, limit=settings.probes)
                     if tried else None)
            if found is not None:
                listed = found[0].external_version_identifiers
                logger.info("version list obtained pinned to version %s", found[1])
            elif arcade and (first_error is None or _is_subscription_refusal(first_error)):
                # Not proof of a missing subscription: check what can be checked,
                # decide at the end of the run (self.held).
                listed = []
                logger.warning("  %s: no version list from Apple - %s; checking the current version and the "
                               "versions already in the catalog", label,
                               "no catalog knows an older version of this game to pin it to" if not tried
                               else f"none of the {tried} known older versions got one")
                if latest:
                    document["latestExternalVersionId"] = str(latest)
                    document.setdefault("versions", {}).setdefault(
                        str(latest), {"status": catalog_module.STATUS_UNKNOWN})
                    force_check.add(str(latest))  # the current version: always re-check it
            else:
                raise RuntimeError(f"Apple didn't return a version list: {first_error}")

        for vid in {str(v) for v in listed}:
            entry = document.setdefault("versions", {}).setdefault(vid, {"status": catalog_module.STATUS_UNKNOWN})
            entry["listedByApple"] = True
        if settings.include_community:
            try:
                for entry in service.list_versions_community(app).entries:
                    if str(entry.external_version_id).isdigit():
                        document.setdefault("versions", {}).setdefault(
                            str(entry.external_version_id), {"status": catalog_module.STATUS_UNKNOWN})
            except AppStoreError:
                pass

        # 2. Details of every version.
        todo = []
        counts = {"ok": 0, "lost": 0, "unknown": 0, "skipped": 0}
        for vid, info in catalog_module.sorted_versions(document):
            status = info.get("status")
            # checkedAt, or a later check that changed nothing and wasn't committed.
            stale = status == "lost" and settings.recheck_after_days > 0 and _older_than(
                max(str(info.get("checkedAt") or ""), str(stamps.get(vid) or "")), settings.recheck_after_days)
            if vid in force_check:
                todo.append(vid)
            elif status == "ok" and not settings.refresh and _outdated(info) and self._backfill_left > 0:
                todo.append(vid)  # recorded by an older collector: the new details
                self._backfill_left -= 1
            elif (status == "ok" and not settings.refresh) or (status == "lost" and not settings.recheck and not stale):
                counts["skipped"] += 1
            else:
                todo.append(vid)
        if settings.max_versions:
            todo = todo[:settings.max_versions]
        subscription_refusals = 0
        stopped = False
        for index, vid in enumerate(todo):
            self.on_progress(label, index, len(todo))
            try:
                metadata = self._call(service.get_version_metadata, account, app, vid)
            except Stopped:
                stopped = True
                break
            except PasswordTokenExpiredError:
                raise
            except Exception as exc:  # noqa: BLE001
                status = catalog_module.STATUS_LOST if _is_refusal(exc) else catalog_module.STATUS_UNKNOWN
                if status == catalog_module.STATUS_LOST and _is_subscription_refusal(exc):
                    subscription_refusals += 1
                catalog_module.merge_version(document, vid, {"status": status, "error": str(exc)[:200], "checkedAt": now()})
                counts[status] += 1
                not_checked = getattr(exc, "not_checked", "")
                if not_checked:
                    logger.info("  %s: unknown - not checked: %s (fallback answered: %s)", vid, not_checked[:100],
                                str(exc)[:80])
                else:
                    logger.info("  %s: %s (%s)", vid, status, str(exc)[:120])
                continue
            catalog_module.merge_version(document, vid, {
                "status": catalog_module.STATUS_OK,
                "version": metadata.display_version,
                "build": metadata.build_number,
                "releaseDate": metadata.release_date.isoformat() if metadata.release_date else None,
                "size": metadata.file_size,
                # As the web UI shows them for Apple's own list; "N/A"/"" left out.
                **_details(metadata),
                "checkedAt": now(),
                "details": DETAILS,
            })
            counts["ok"] += 1
            logger.info("  %s: ok v%s", vid, metadata.display_version)
        self.on_progress(label, len(todo), len(todo))

        checked = counts["ok"] + counts["lost"] + counts["unknown"]
        document["updatedAt"] = now()
        document["schema"] = catalog_module.SCHEMA
        if arcade and counts["ok"]:
            ok_vid = next(vid for vid, info in catalog_module.sorted_versions(document)
                          if info.get("status") == catalog_module.STATUS_OK)
            self._confirm_arcade(app.id, ok_vid)
        if arcade and listed == [] and not checked:
            # Nothing to check, but still part of the subscription decision.
            logger.warning("  %s: no version list and no versions to check - deciding at the end of the run "
                           "whether it's the subscription", label)
            self.held.append((label, app.id, None, sha, counts))
            return counts
        if arcade and checked and counts["ok"] == 0 and subscription_refusals == checked and not stopped:
            # Everything refused with "Subscription Required": the subscription
            # or this game? Decided at the end of the run (run()).
            logger.warning("  %s: Apple refused all %d checked versions with \"Subscription Required\" - "
                           "deciding at the end of the run whether it's the subscription", label, checked)
            self.held.append((label, app.id, document, sha, counts))
            return counts
        self._label_current(service, account, app, document)
        self._save(app.id, document, sha, counts, partial=stopped)
        if stopped:
            raise Stopped("stopped (progress so far was saved)")
        return counts

    # -- Apple Arcade subscription ----------------------------------------------

    def _reference_path(self) -> Path:
        return Path(self.session.base) / "arcade_reference.json"

    def _confirm_arcade(self, app_id: int, version_id: str) -> None:
        """An Arcade version was served: the subscription works. Remember a
        few such versions (per profile) to re-check it in later runs."""
        self.arcade_confirmed = True
        path = self._reference_path()
        try:
            refs = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            refs = []
        refs = [{"appId": int(app_id), "versionId": str(version_id), "checkedAt": now()}] + \
            [r for r in refs if isinstance(r, dict) and r.get("appId") != int(app_id)]
        try:
            path.write_text(json.dumps(refs[:3], indent=1), encoding="utf-8")
        except OSError as exc:
            logger.debug("Arcade reference not saved: %s", exc)

    def _verify_arcade(self) -> str:
        """Re-check versions that worked before. Returns how the subscription
        was confirmed, or "" if it couldn't be."""
        try:
            refs = json.loads(self._reference_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            refs = []
        seen = {(r.get("appId"), str(r.get("versionId"))) for r in refs if isinstance(r, dict)}
        refs += [r for r in self._catalog_references() if (r["appId"], r["versionId"]) not in seen]
        if not refs:
            logger.info("no Apple Arcade version has been served to this profile before and the catalog has no "
                        "confirmed version of another Arcade game - nothing to confirm the subscription with")
        service = self.session.service
        account = self.session.account()
        for ref in refs:
            try:
                app = resolve_app(service, account, str(ref["appId"]))
                self._call(service.get_version_metadata, account, app, str(ref["versionId"]))
            except Stopped:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.info("subscription check on app %s version %s: %s", ref.get("appId"), ref.get("versionId"),
                            str(exc)[:120])
                continue
            self._confirm_arcade(ref["appId"], ref["versionId"])
            return f"app {ref['appId']} version {ref['versionId']} is still served"
        return ""

    def _catalog_references(self, limit: int = 3) -> List[dict]:
        """Versions of other Arcade games the catalog recorded as ok (newest
        first): the same check when this profile has no references of its own
        yet. Local JSON files first (no requests), then the repository."""
        held = {int(h[1]) for h in self.held}
        found: List[dict] = []

        def take(document) -> None:
            if not isinstance(document, dict) or not document.get("arcade"):
                return
            try:
                app_id = int(document.get("appId") or 0)
            except (TypeError, ValueError):
                return
            if not app_id or app_id in held or any(r["appId"] == app_id for r in found):
                return
            for vid, info in self.catalog.sorted_versions(document):
                if info.get("status") == self.catalog.STATUS_OK:
                    found.append({"appId": app_id, "versionId": str(vid)})
                    return

        out_dir = Path(self.settings.output_dir or ".")
        try:
            for path in sorted(out_dir.glob("*.json")):
                if len(found) >= limit:
                    break
                if path.stem.isdigit():
                    try:
                        take(json.loads(path.read_text(encoding="utf-8")))
                    except (OSError, ValueError):
                        continue
        except OSError:
            pass
        if self.repo is not None and len(found) < limit:
            try:
                for app_id in self.repo.list_app_ids()[:30]:
                    if len(found) >= limit:
                        break
                    if int(app_id) not in held:
                        take(self.repo.read(int(app_id))[0])
            except Exception as exc:  # noqa: BLE001
                logger.info("catalog not searched for a reference version: %s", str(exc)[:120])
        if found:
            logger.info("subscription check: trying %d confirmed version(s) of other Arcade games from the catalog",
                        len(found))
        return found

    def _settle_held(self) -> Optional[int]:
        """Games whose every checked version was refused: record them (as
        lost) if the subscription is confirmed. Returns how many of them had
        nothing to record, or None for the subscription error."""
        if not self.held:
            return 0
        how = "another Apple Arcade game was served in this run" if self.arcade_confirmed else self._verify_arcade()
        if not how:
            names = ", ".join(h[0] for h in self.held)
            logger.error("SUBSCRIPTION: Apple refused every checked version of %s with \"Subscription Required\" "
                         "and the subscription couldn't be confirmed on a version that worked before - the account "
                         "has no active Apple Arcade subscription (or Apple doesn't see it). Nothing was recorded "
                         "for these games.", names)
            return None
        unrecorded = 0
        for label, app_id, document, sha, counts in self.held:
            if document is None:
                logger.error("%s: no version list from Apple and nothing to check, although the subscription "
                             "works (%s) - a limitation of this tool; nothing recorded", label, how)
                unrecorded += 1
                continue
            logger.warning("%s: every checked version refused, although the subscription works (%s) - a "
                           "limitation of this tool, recorded as lost", label, how)
            self._save(app_id, document, sha, counts)
        self.held = []
        return unrecorded

    def _save(self, app_id: int, document: dict, sha, counts, partial: bool = False) -> None:
        catalog_module = self.catalog

        def message_for(doc: dict) -> str:
            # Title (kept under GitHub's 72 characters): the file's totals after
            # this write. Body: what this run checked.
            total = _status_totals(doc)
            checked = counts["ok"] + counts["lost"] + counts["unknown"]
            title = (f"app {app_id}: {total['ok']} ok, {total['lost']} lost, {total['unknown']} unknown"
                     + ("; partial" if partial else ""))
            body = (f"Checked {checked}: {counts['ok']} ok, {counts['lost']} lost, {counts['unknown']} unknown."
                    if checked else "Nothing re-checked.")
            return f"{title}\n\n{body}"

        message = message_for(document)
        original = self._originals.pop(int(app_id), None)
        if original is not None and original == _content(document) and self.repo is not None \
                and not self.settings.dry_run:
            # Only check times changed: no commit of its own; the run's
            # common "checked, no changes" commit carries them.
            self.unchanged[int(app_id)] = document
            logger.info("no changes for app %s - its check time goes into the run's common commit", app_id)
            return
        # A commit after all: it carries the check times kept locally until now.
        for vid, stamp in load_check_stamps().get(str(app_id), {}).items():
            info = (document.get("versions") or {}).get(vid)
            if info is not None and stamp > str(info.get("checkedAt") or ""):
                info["checkedAt"] = stamp
        forget_check_stamps(app_id)
        if self.settings.dry_run or self.repo is None:
            out_dir = Path(self.settings.output_dir or ".")
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / f"{app_id}.json"
            out.write_text(catalog_module.dump(document), encoding="utf-8")
            logger.info("written to %s (dry run): %s", out, message.replace("\n\n", " - "))
            return
        for _ in range(3):
            try:
                self.repo.write(app_id, document, sha, message)
                logger.info("saved to %s (%s)", self.repo.describe(), message.replace("\n\n", " - "))
                return
            except catalog_module.CatalogError as exc:
                if str(exc) != "conflict":
                    raise
                # Written by someone else meanwhile: merge this run's results into it.
                fresh, sha = self.repo.read(app_id)
                if fresh:
                    for vid, info in (document.get("versions") or {}).items():
                        if info.get("checkedAt"):
                            catalog_module.merge_version(fresh, vid, info)
                    for key in ("bundleId", "name", "arcade", "latestExternalVersionId", "updatedAt", "schema"):
                        if document.get(key) is not None:
                            fresh[key] = document[key]
                    document = fresh
                    message = message_for(document)  # totals of the merged file
        raise RuntimeError("catalog file keeps changing - try again")

    # -- whole run -------------------------------------------------------------

    def catalog_apps(self) -> List[str]:
        """App ids that already have a file in the repository."""
        if self.repo is None:
            return []
        return self.repo.list_app_ids()

    def run(self, apps: List[str]) -> int:
        try:
            return self._run(apps)
        finally:
            if not self.defer_unchanged:
                self.flush_unchanged()

    def flush_unchanged(self) -> None:
        """One commit with the new check times of every file the run left
        otherwise unchanged (so the catalog shows they were checked)."""
        pending, self.unchanged = self.unchanged, {}
        if not pending or self.repo is None:
            return
        catalog_module = self.catalog
        for _attempt in range(3):
            files = {}
            for app_id, document in pending.items():
                fresh, _sha = self.repo.read(app_id)
                base = fresh if isinstance(fresh, dict) else document
                for vid, info in (document.get("versions") or {}).items():
                    old = (base.get("versions") or {}).get(vid)
                    if old is not None and old.get("status") == info.get("status") \
                            and str(info.get("checkedAt") or "") > str(old.get("checkedAt") or ""):
                        old["checkedAt"] = info["checkedAt"]
                base["updatedAt"] = document.get("updatedAt") or now()
                files[f"{getattr(self.repo, 'prefix', 'apps')}/{int(app_id)}.json"] = catalog_module.dump(base)
            message = f"checked, no changes: {len(pending)} app{'s' if len(pending) != 1 else ''}"
            try:
                if commit_files(self.repo, files, message):
                    logger.info("saved to %s (%s)", self.repo.describe(), message)
                    return
            except Exception as exc:  # noqa: BLE001
                logger.warning("check times not committed: %s", str(exc)[:200])
                break
        # Not committed: kept locally, so the next run doesn't re-check them
        # and the next real commit of each file carries them.
        for app_id, document in pending.items():
            remember_check_stamps(app_id, document)

    def _label_current(self, service, account, app, document: dict) -> None:
        """The newest recorded version without an App Store label gets one if
        it is the version on sale now (catalog API / public lookup, no download
        request). "labelChecked" keeps it from being asked again when the App
        Store sells a version not recorded here."""
        versions = document.get("versions") or {}
        ok = [vid for vid, info in versions.items() if str(vid).isdigit() and info.get("status") == "ok"]
        if not ok:
            return
        newest = max(ok, key=int)
        if versions[newest].get("storeLabel") or document.get("labelChecked") == newest:
            return
        try:
            current_id, label = service.current_store_version(account, app)
        except Exception as exc:  # noqa: BLE001 - only a label
            logger.debug("current App Store version of %s: %s", app.id, exc)
            return
        if not current_id or (current_id == newest and not label):
            return  # not known now: asked again next run
        if current_id == newest:
            versions[newest]["storeLabel"] = label
            logger.info("   App Store label of %s: %s", newest, label)
        else:
            document["labelChecked"] = newest

    def _nothing_due(self, document: dict, stamps: Dict[str, str]) -> bool:
        """No version this run would check anyway (settings and statuses)."""
        settings = self.settings
        if settings.refresh or settings.recheck or settings.include_community:
            return False
        for vid, info in (document.get("versions") or {}).items():
            status = info.get("status")
            if status not in ("ok", "lost"):
                return False
            if _outdated(info) and self._backfill_left > 0:
                return False
            if status == "lost" and settings.recheck_after_days > 0 and _older_than(
                    max(str(info.get("checkedAt") or ""), str(stamps.get(vid) or "")), settings.recheck_after_days):
                return False
        return True

    def prepare(self, apps: List[str]) -> None:
        """Before the run: every app's App Store state in a few requests, and
        the whole catalog in one download instead of a request per app."""
        specs = [a.split("#", 1)[0].strip() for a in apps if a.strip()]
        try:
            account = self.session.account() if self.session else None
            country = self.session.service._country_code_from_storefront(account.store_front).lower() \
                if account else "us"
        except Exception:  # noqa: BLE001
            country = "us"
        self._lookup = store_states(specs, (country, "us"))
        if self.repo is not None and not self.settings.dry_run:
            try:
                self._files = download_catalog(self.repo)
                logger.info("catalog read in one download: %d files", len(self._files))
            except Exception as exc:  # noqa: BLE001
                logger.info("catalog not downloaded in one go (%s) - files read one by one", str(exc)[:120])
                self._files = {}

    def _run(self, apps: List[str]) -> int:
        self.prepare(apps)
        failed = 0
        for spec in apps:
            if self.stop_event.is_set():
                break
            try:
                counts = self.collect_app(spec)
                logger.info("   -> %(ok)d ok, %(lost)d lost, %(unknown)d unknown, %(skipped)d already known", counts)
            except NoSubscriptionError as exc:
                logger.error("SUBSCRIPTION: %s", exc)
                return EXIT_NO_SUBSCRIPTION
            except SignInError as exc:
                logger.error("%s", exc)
                return EXIT_AUTH
            except Stopped as exc:
                logger.warning("%s", exc)
                failed += 1
                break
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.error("%s: %s", spec, exc)
        try:
            unrecorded = self._settle_held()
            if unrecorded is None:
                return EXIT_NO_SUBSCRIPTION
            failed += unrecorded
        except Stopped:
            logger.warning("stopped - games refused entirely were not recorded")
            return EXIT_PARTIAL
        if self.stop_event.is_set():
            return EXIT_PARTIAL
        return EXIT_PARTIAL if failed else EXIT_OK
