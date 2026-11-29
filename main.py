#!/usr/bin/env python3
"""IG-OSINT-ENGINE - CLI + interactive shell entry point (v1.3).

Bare run (python main.py)        -> interactive osintgram-style shell
With a subcommand                -> one-shot CLI (for scripts/cron)
--yes                            -> assume consent for HIGH-risk ops (cron)
--cookies works in BOTH positions now.
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from modules.harvester import HarvestError, InstagramHarvester
from modules.analyzer import GraphAnalyzer, TemporalProfiler
from modules.media_handler import EXIFExtractor, MediaDownloader
from modules.monitor import ChangeDetector
from modules.recon import run_full_recon
from modules.guardian import SessionGuardian
from modules.shell import InteractiveShell

BANNER = r"""
██╗  ██████╗     ██████╗ ███████╗██╗███╗   ██╗████████╗
██║ ██╔════╝     ██╔═══██╗██╔════╝██║████╗  ██║╚══██╔══╝
██║ ██║  ███╗    ██║   ██║███████╗██║██╔██╗ ██║   ██║
██║ ██║   ██║    ██║   ██║╚════██║██║██║╚██╗██║   ██║
██║ ╚██████╔╝    ╚██████╔╝███████║██║██║ ╚████║   ██║
╚═╝  ╚═════╝      ╚═════╝ ╚══════╝╚═╝╚═╝  ╚═══╝   ╚═╝
        ███████╗███╗   ██╗ ██████╗ ██╗███╗   ██╗███████╗
        ██╔════╝████╗  ██║██╔════╝ ██║████╗  ██║██╔════╝
        █████╗  ██╔██╗ ██║██║  ███╗██║██╔██╗ ██║█████╗
        ██╔══╝  ██║╚██╗██║██║   ██║██║██║╚██╗██║██╔══╝
        ███████╗██║ ╚████║╚██████╔╝██║██║ ╚████║███████╗
        ╚══════╝╚═╝  ╚═══╝ ╚═════╝ ╚═╝╚═╝  ╚═══╝╚══════╝
"""


def print_banner():
    cyan, mag, dim, reset = "\033[96m", "\033[95m", "\033[2m", "\033[0m"
    print(cyan + BANNER + reset)
    print(mag + "  Modular Instagram Intelligence Framework   v1.3.0" + reset)
    print(dim + "  Pillars: Graph | Temporal | GeoOSINT | Monitor | Recon")
    print(f"  Session start: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print("  Ethical use only: public data + authorized research." + reset)


def setup_argument_parser():
    parser = argparse.ArgumentParser(
        prog="ig-osint-engine",
        description="Modular Instagram OSINT engine. Run with no arguments "
                    "for the interactive shell.",
        epilog="Discover commands: 'python main.py -h', "
               "'python main.py <cmd> -h', or the in-shell 'help'.",
    )
    parser.add_argument("--version", action="version", version="ig-osint-engine 1.3.0")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--base-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--cookies", default=None)
    parser.add_argument("--yes", "-y", action="store_true",
                        help="Assume consent for HIGH-risk ops (scripted/cron)")

    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("harvest", help="Collect profile, posts, followers")
    p.add_argument("--username", required=True)
    p.add_argument("--posts", type=int, default=50)
    p.add_argument("--followers", type=int, default=100)
    p.add_argument("--following", type=int, default=100)
    p.add_argument("--profile-only", action="store_true")

    p = sub.add_parser("analyze", help="Graph + temporal analysis (offline)")
    p.add_argument("--username", required=True)
    p.add_argument("--graph", action="store_true")
    p.add_argument("--communities", action="store_true")
    p.add_argument("--influential", type=int, default=0)
    p.add_argument("--temporal", action="store_true")
    p.add_argument("--mutual", nargs=2, metavar=("USER1", "USER2"))

    p = sub.add_parser("media", help="Download media + EXIF/geotag intel")
    p.add_argument("--username", required=True)
    p.add_argument("--download", action="store_true")
    p.add_argument("--exif", action="store_true")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--location-timeline", action="store_true")

    p = sub.add_parser("monitor", help="Change detection")
    p.add_argument("--username", required=True)
    p.add_argument("--check", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--setup-continuous", action="store_true")
    p.add_argument("--interval", type=int, default=1)

    p = sub.add_parser("compare", help="Compare two accounts")
    p.add_argument("--username1", required=True)
    p.add_argument("--username2", required=True)
    p.add_argument("--mutual-followers", action="store_true")

    p = sub.add_parser("recon", help="Pillar 5 indirect recon")
    p.add_argument("--username", required=True)
    p.add_argument("--hibp-key", default=None,
                       help="Optional HaveIBeenPwned API key")
    p.add_argument("--skip-platforms", action="store_true")

    return parser


def _snap_list(harvester, username, dtype):
    snap = harvester.get_latest_snapshot(username, dtype)
    if not snap:
        return None
    data = snap.get("data")
    return data if isinstance(data, list) else None


def _guard_ok(guardian, action, amount, approx, assume_yes):
    ok, why = guardian.preflight(True)
    if not ok:
        print(f"[GUARDIAN] Blocked: {why}")
        return False
    if not guardian.confirm(action, amount, assume_yes=assume_yes):
        return False
    guardian.register_requests(approx)
    return True


def cmd_harvest(args, guardian):
    from math import ceil
    h = InstagramHarvester(str(args.base_path))
    if args.cookies:
        h.load_session_cookies(args.cookies)
    big = max(args.followers, args.following)
    if not args.profile_only and not _guard_ok(
            guardian, "followers", big, ceil(big / 50) * 2 + ceil(args.posts / 12),
            args.yes):
        return
    profile = h.fetch_user_profile(args.username)
    if not args.profile_only:
        h.fetch_user_posts(args.username, args.posts)
        h.fetch_followers(args.username, args.followers)
        h.fetch_following(args.username, args.following)
    print(f"[MAIN] @{profile.get('username')} | followers "
          f"{profile.get('followers_count')} | following "
          f"{profile.get('following_count')} | posts {profile.get('posts_count')}")


def cmd_analyze(args, guardian):
    h = InstagramHarvester(str(args.base_path))
    out = str(args.out_path)
    if args.graph or args.communities or args.influential:
        followers = _snap_list(h, args.username, "followers")
        following = _snap_list(h, args.username, "following")
        if followers and following:
            ga = GraphAnalyzer()
            ga.build_network_from_followers(args.username, followers, following)
            ga.export_graphml(f"{args.username}_network.graphml", out)
            if args.communities:
                c = ga.detect_communities()
                print(f"[MAIN] Communities: {c['num_communities']}")
            if args.influential > 0:
                for n in ga.find_influential_nodes(args.influential)[:10]:
                    print(f"  @{n['username']} score={n['combined_score']}")
    if args.temporal:
        posts = _snap_list(h, args.username, "posts")
        if posts:
            tp = TemporalProfiler()
            tp.load_posts_data(posts)
            hm = tp.generate_activity_heatmap()
            print(f"[MAIN] Peak: {hm['peak_activity']['day']} "
                  f"{hm['peak_activity']['hour_utc']} UTC")
            tp.generate_temporal_report(f"{args.username}_temporal_report.json", out)
    if args.mutual:
        f1 = _snap_list(h, args.mutual[0], "followers")
        f2 = _snap_list(h, args.mutual[1], "followers")
        if f1 and f2:
            ga = GraphAnalyzer()
            r = ga.find_mutual_connections(args.mutual[0], args.mutual[1], f1, f2)
            print(f"[MAIN] Mutual: {r['mutual_count']} "
                  f"(Jaccard {r['jaccard_similarity']})")


def cmd_media(args, guardian):
    h = InstagramHarvester(str(args.base_path))
    posts = _snap_list(h, args.username, "posts")
    if not posts:
        print("[MAIN] No posts snapshot. Harvest first.")
        return
    posts = posts[:args.limit]
    dl = MediaDownloader(str(args.base_path))
    if args.download:
        if not _guard_ok(guardian, "media", len(posts), len(posts), args.yes):
            return
        res = dl.batch_download_posts(posts, args.username)
        print(f"[MAIN] Downloaded {sum(1 for r in res if r['success'])}"
              f"/{len(res)} files.")
    if args.exif:
        user_dir = dl.media_dir / MediaDownloader._safe_name(args.username)
        files = []
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            files += sorted(user_dir.glob(f"*{ext}"))
        if files:
            ex = EXIFExtractor()
            ex.batch_extract_exif([str(p) for p in files])
            ex.export_exif_report(f"{args.username}_exif_report.json", out=str(args.out_path), posts=posts)


def cmd_monitor(args, guardian):
    det = ChangeDetector(str(args.base_path))
    if args.check:
        h = InstagramHarvester(str(args.base_path))
        if args.cookies:
            h.load_session_cookies(args.cookies)
        if not _guard_ok(guardian, "monitor", 0, 2, args.yes):
            return
        profile = h.fetch_user_profile(args.username)
        posts = h.fetch_user_posts(args.username, 30)
        det.detect_changes(args.username, profile, posts)
    if args.report:
        det.generate_monitoring_report(args.username)
    if args.setup_continuous:
        det.setup_continuous_monitoring(args.username, args.interval)


def cmd_compare(args, guardian):
    h = InstagramHarvester(str(args.base_path))
    if args.mutual_followers:
        f1 = _snap_list(h, args.username1, "followers")
        f2 = _snap_list(h, args.username2, "followers")
        if f1 and f2:
            ga = GraphAnalyzer()
            r = ga.find_mutual_connections(args.username1, args.username2, f1, f2)
            print(f"[MAIN] Mutual: {r['mutual_count']} "
                  f"| Jaccard {r['jaccard_similarity']}")


def cmd_recon(args, guardian):
    h = InstagramHarvester(str(args.base_path))
    if args.cookies:
        h.load_session_cookies(args.cookies)
    if not _guard_ok(guardian, "recon", 0, 2, args.yes):
        return
    posts = _snap_list(h, args.username, "posts")
    run_full_recon(h, args.username, str(args.out_path),
                   hibp_api_key=args.hibp_key,
                   check_platforms=not args.skip_platforms,
                   posts=posts or [])


def main():
    parser = setup_argument_parser()
    args = parser.parse_args()

    base = Path(args.base_dir).expanduser() if args.base_dir \
        else Path(__file__).resolve().parent
    args.base_path = base
    args.out_path = Path(args.output_dir).expanduser() if args.output_dir \
        else base / "output"
    args.out_path.mkdir(parents=True, exist_ok=True)
    guardian = SessionGuardian(str(base))

    # No subcommand -> interactive shell (banner shown once inside)
    if not args.command:
        InteractiveShell(base, args.out_path, banner_fn=print_banner,
                         cookies=args.cookies).run()
        return

    print_banner()
    handlers = {
        "harvest": cmd_harvest, "analyze": cmd_analyze, "media": cmd_media,
        "monitor": cmd_monitor, "compare": cmd_compare, "recon": cmd_recon,
    }
    try:
        handlers[args.command](args, guardian)
    except KeyboardInterrupt:
        print("\n[MAIN] Cancelled.")
    except (HarvestError, ValueError) as exc:
        if "429" in str(exc):
            guardian.record_429()
        print(f"[MAIN] Error: {exc}")
        sys.exit(1)
    except Exception as exc:
        if args.verbose:
            raise
        print(f"[MAIN] Unexpected error: {exc} (use --verbose for traceback)")
        sys.exit(1)


if __name__ == "__main__":
    main()
