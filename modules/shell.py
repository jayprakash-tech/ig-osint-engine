"""Interactive shell - osintgram-style UX for ig-osint-engine.

Banner once at startup, then a friendly prompt. Every network operation
passes through SessionGuardian (budget, cooldown, consent).
"""

import shlex
from math import ceil

from .analyzer import GraphAnalyzer, TemporalProfiler
from .guardian import SessionGuardian
from .harvester import HarvestError, InstagramHarvester
from .media_handler import EXIFExtractor, MediaDownloader
from .monitor import ChangeDetector
from .recon import run_full_recon

HELP_TEXT = """
Available commands:
  target <username>      set the current target
  cookies <path>         load session cookies from JSON file
  profile                fetch profile only (low risk)
  posts [n]              harvest posts (default 50)
  followers [n]          harvest followers (default 100, >200 = HIGH risk)
  following [n]          harvest following (default 100)
  graph                  build + export network graph from snapshots
  temporal               activity heatmap + caption forensics from snapshots
  mutual <u1> <u2>       mutual followers between two harvested accounts
  media [n]              download media from latest posts snapshot
  exif                   extract EXIF + location timeline from downloads
  recon                  Pillar 5 indirect recon on current target
  monitor                one change-detection check on current target
  status                 guardian budget/cooldown + session status
  banner                 re-display the logo
  help                   this menu
  exit                   quit the shell
"""


class InteractiveShell:
    COMMANDS = ["target", "cookies", "profile", "posts", "followers",
                "following", "graph", "temporal", "mutual", "media",
                "exif", "recon", "monitor", "status", "banner", "help"]

    def __init__(self, base_dir, out_dir, banner_fn=None, cookies=None):
        self.base = base_dir
        self.out = out_dir
        self.banner_fn = banner_fn
        self.guardian = SessionGuardian(str(base_dir))
        self.harvester = InstagramHarvester(str(base_dir))
        self.target = None
        if cookies:
            self.harvester.load_session_cookies(cookies)

    # ---------------- helpers ----------------

    @staticmethod
    def _int(args, idx, default):
        try:
            return int(args[idx])
        except (IndexError, ValueError):
            return default

    def _require_target(self):
        if not self.target:
            print("[SHELL] Set a target first: target <username>")
            return False
        return True

    def _snap(self, dtype):
        if not self._require_target():
            return None
        snap = self.harvester.get_latest_snapshot(self.target, dtype)
        if not snap:
            print(f"[SHELL] No '{dtype}' snapshot yet. Harvest first.")
            return None
        return snap.get("data")

    def _net_guard(self, action, amount, approx_requests):
        ok, why = self.guardian.preflight(True)
        if not ok:
            print(f"[GUARDIAN] Blocked: {why}")
            return False
        if not self.guardian.confirm(action, amount):
            return False
        self.guardian.register_requests(approx_requests)
        return True

    # ---------------- commands ----------------

    def do_help(self, *a):
        print(HELP_TEXT)

    def do_banner(self, *a):
        if self.banner_fn:
            self.banner_fn()

    def do_status(self, *a):
        st = self.guardian.status()
        print(f"[SHELL] target: {self.target or '-'} | "
              f"cookies: {'loaded' if self.harvester.session.cookies else 'none'}")
        print(f"[GUARDIAN] {st['requests_today']}/{st['daily_budget']} requests "
              f"today | remaining {st['budget_remaining']} | "
              f"cooldown: {st['cooldown_until'] or 'none'}")

    def do_target(self, *a):
        if not a:
            print("[SHELL] Usage: target <username>")
            return
        self.target = a[0].lstrip("@").lower()
        print(f"[SHELL] Target set: @{self.target}")

    def do_cookies(self, *a):
        if not a:
            print("[SHELL] Usage: cookies <path>")
            return
        self.harvester.load_session_cookies(a[0])

    def do_profile(self, *a):
        if not self._require_target():
            return
        if not self._net_guard("profile", 0, 1):
            return
        p = self.harvester.fetch_user_profile(self.target)
        print(f"[SHELL] @{p.get('username')} | followers "
              f"{p.get('followers_count')} | following {p.get('following_count')} "
              f"| posts {p.get('posts_count')} | private {p.get('is_private')}")

    def do_posts(self, *a):
        if not self._require_target():
            return
        n = self._int(a, 0, 50)
        if not self._net_guard("posts", n, ceil(n / 12)):
            return
        posts = self.harvester.fetch_user_posts(self.target, n)
        print(f"[SHELL] {len(posts)} posts saved to snapshot.")

    def do_followers(self, *a):
        if not self._require_target():
            return
        n = self._int(a, 0, 100)
        if not self._net_guard("followers", n, ceil(n / 50)):
            return
        f = self.harvester.fetch_followers(self.target, n)
        print(f"[SHELL] {len(f)} followers saved to snapshot.")

    def do_following(self, *a):
        if not self._require_target():
            return
        n = self._int(a, 0, 100)
        if not self._net_guard("following", n, ceil(n / 50)):
            return
        f = self.harvester.fetch_following(self.target, n)
        print(f"[SHELL] {len(f)} following saved to snapshot.")

    def do_graph(self, *a):
        followers = self._snap("followers")
        following = self._snap("following")
        if followers is None or following is None:
            return
        ga = GraphAnalyzer()
        ga.build_network_from_followers(self.target, followers, following)
        ga.export_graphml(f"{self.target}_network.graphml", str(self.out))
        print(f"[SHELL] Stats: {ga.get_network_statistics()}")

    def do_temporal(self, *a):
        posts = self._snap("posts")
        if posts is None:
            return
        tp = TemporalProfiler()
        tp.load_posts_data(posts)
        hm = tp.generate_activity_heatmap()
        print(f"[SHELL] Peak: {hm['peak_activity']['day']} "
              f"{hm['peak_activity']['hour_utc']} UTC")
        tp.export_heatmap_csv(f"{self.target}_heatmap.csv", str(self.out))
        tp.generate_temporal_report(f"{self.target}_temporal_report.json",
                                    str(self.out))

    def do_mutual(self, *a):
        if len(a) < 2:
            print("[SHELL] Usage: mutual <user1> <user2>")
            return
        f1 = self._snap_for(a[0], "followers")
        f2 = self._snap_for(a[1], "followers")
        if f1 is None or f2 is None:
            return
        ga = GraphAnalyzer()
        r = ga.find_mutual_connections(a[0], a[1], f1, f2)
        print(f"[SHELL] Mutual: {r['mutual_count']} "
              f"(Jaccard {r['jaccard_similarity']})")

    def _snap_for(self, username, dtype):
        snap = self.harvester.get_latest_snapshot(username, dtype)
        if not snap:
            print(f"[SHELL] No '{dtype}' snapshot for @{username}.")
            return None
        return snap.get("data")

    def do_media(self, *a):
        posts = self._snap("posts")
        if posts is None:
            return
        n = self._int(a, 0, 20)
        posts = posts[:n]
        if not self._net_guard("media", n, n):
            return
        dl = MediaDownloader(str(self.base))
        res = dl.batch_download_posts(posts, self.target)
        print(f"[SHELL] Downloaded {sum(1 for r in res if r['success'])}"
              f"/{len(res)} files.")

    def do_exif(self, *a):
        posts = self._snap("posts") or []
        dl = MediaDownloader(str(self.base))
        user_dir = dl.media_dir / MediaDownloader._safe_name(self.target or "")
        files = []
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            files += sorted(user_dir.glob(f"*{ext}"))
        if not files:
            print("[SHELL] No downloaded images. Run 'media' first.")
            return
        ex = EXIFExtractor()
        ex.batch_extract_exif([str(p) for p in files])
        ex.export_exif_report(f"{self.target}_exif_report.json",
                              str(self.out), posts=posts)

    def do_recon(self, *a):
        if not self._require_target():
            return
        if not self._net_guard("recon", 0, 2):
            return
        posts = self._snap("posts")
        run_full_recon(self.harvester, self.target, str(self.out),
                       posts=posts or [])

    def do_monitor(self, *a):
        if not self._require_target():
            return
        if not self._net_guard("monitor", 0, 2):
            return
        profile = self.harvester.fetch_user_profile(self.target)
        posts = self.harvester.fetch_user_posts(self.target, 30)
        det = ChangeDetector(str(self.base))
        det.detect_changes(self.target, profile, posts)

    # ---------------- loop ----------------

    def run(self):
        if self.banner_fn:
            self.banner_fn()
        print("[SHELL] Interactive mode. Type 'help' for commands, "
              "'exit' to quit.")
        while True:
            prompt = (f"ig-osint(@{self.target})> " if self.target
                      else "ig-osint> ")
            try:
                line = input(prompt).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            try:
                parts = shlex.split(line)
            except ValueError:
                print("[SHELL] Bad quoting.")
                continue
            cmd, args = parts[0].lower(), parts[1:]
            if cmd in ("exit", "quit"):
                print("[SHELL] Session closed. Stay safe.")
                break
            if cmd not in self.COMMANDS:
                print(f"[SHELL] Unknown command '{cmd}'. Type 'help'.")
                continue
            try:
                getattr(self, "do_" + cmd)(*args)
            except HarvestError as exc:
                if "429" in str(exc):
                    self.guardian.record_429()
                print(f"[SHELL] Harvest error: {exc}")
            except ValueError as exc:
                print(f"[SHELL] {exc}")
            except KeyboardInterrupt:
                print("\n[SHELL] Interrupted - back to prompt.")
