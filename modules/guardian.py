"""SessionGuardian - ban protection, request budgeting, consent gates.

Philosophy: protect the burner session first, gather intel second.
HIGH-risk operations require typed consent; MEDIUM gets a soft warning;
LOW runs silent. A daily request budget and post-429 cooldown keep the
account under Instagram's radar.
"""

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

STATE_NAME = "guardian_state.json"
RISK_LOW, RISK_MEDIUM, RISK_HIGH = "LOW", "MEDIUM", "HIGH"

DAILY_REQUEST_BUDGET = 300
COOLDOWN_AFTER_429_MIN = 30
HIGH_FOLLOWER_THRESHOLD = 200
HIGH_POST_THRESHOLD = 100
HIGH_MEDIA_THRESHOLD = 20


class SessionGuardian:
    """Enforces budgets, cooldowns, and consent for risky operations."""

    def __init__(self, base_dir: str = "~/ig_toolkit",
                 daily_budget: int = DAILY_REQUEST_BUDGET):
        self.base_dir = Path(base_dir).expanduser()
        self.state_dir = self.base_dir / "data"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / STATE_NAME
        self.daily_budget = daily_budget
        self.state = self._load()

    def _load(self) -> Dict:
        if self.state_file.exists():
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (ValueError, OSError):
                pass
        return {"day": self._today(), "requests_today": 0,
                "cooldown_until": None, "consent_log": []}

    def _save(self):
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2, default=str)

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _roll_day(self):
        if self.state.get("day") != self._today():
            self.state["day"] = self._today()
            self.state["requests_today"] = 0

    # ---------------- budget & cooldown ----------------

    def register_requests(self, n: int):
        self._roll_day()
        self.state["requests_today"] = int(self.state.get("requests_today", 0)) + n
        self._save()

    def budget_remaining(self) -> int:
        self._roll_day()
        return max(0, self.daily_budget - int(self.state.get("requests_today", 0)))

    def record_429(self, minutes: int = COOLDOWN_AFTER_429_MIN):
        until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        self.state["cooldown_until"] = until.isoformat()
        self._save()
        print(f"[GUARDIAN] 429 recorded. Hard cooldown until {until:%H:%M:%S} UTC.")
        print("[GUARDIAN] Network calls are blocked until then - this protects "
              "the account from ban escalation.")

    def cooldown_active(self) -> Optional[str]:
        raw = self.state.get("cooldown_until")
        if not raw:
            return None
        try:
            until = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if datetime.now(timezone.utc) < until:
            return until.isoformat()
        self.state["cooldown_until"] = None
        self._save()
        return None

    # ---------------- risk assessment ----------------

    @staticmethod
    def assess(action: str, amount: int = 0) -> Tuple[str, List[str]]:
        reasons: List[str] = []
        risk = RISK_LOW
        if action in ("followers", "following"):
            if amount > HIGH_FOLLOWER_THRESHOLD:
                risk = RISK_HIGH
                reasons.append(f"pulling {amount} connections is pagination-heavy "
                               "- the #1 trigger for burner bans")
            elif amount > 50:
                risk = RISK_MEDIUM
                reasons.append(f"{amount} connections = multiple paginated requests")
        elif action == "posts":
            if amount > HIGH_POST_THRESHOLD:
                risk = RISK_HIGH
                reasons.append(f"{amount} posts = many feed pages in one session")
            elif amount > 30:
                risk = RISK_MEDIUM
                reasons.append(f"{amount} posts = several paginated requests")
        elif action in ("media", "download"):
            if amount > HIGH_MEDIA_THRESHOLD:
                risk = RISK_HIGH
                reasons.append(f"bulk-downloading {amount} media files spikes "
                               "CDN traffic")
            elif amount > 0:
                risk = RISK_MEDIUM
                reasons.append("media downloads generate CDN requests")
        elif action == "recon":
            risk = RISK_MEDIUM
            reasons.append("cross-platform sweep touches ~26 external sites")
        elif action == "monitor":
            risk = RISK_MEDIUM
            reasons.append("monitor fetches profile + posts on each check")
        return risk, reasons

    # ---------------- consent ----------------

    def confirm(self, action: str, amount: int = 0,
                assume_yes: bool = False) -> bool:
        risk, reasons = self.assess(action, amount)
        if risk == RISK_LOW:
            return True
        label = f"'{action}'" + (f" ({amount})" if amount else "")
        print(f"\n[GUARDIAN] Risk level: {risk} for {label}")
        for r in reasons:
            print(f"  - {r}")
        if risk == RISK_MEDIUM:
            if assume_yes:
                return True
            answer = input("  Continue anyway? [Y/n] ").strip().lower()
            return answer in ("", "y", "yes")
        print("[GUARDIAN] HIGH RISK: this is the kind of operation that gets "
              "burner accounts checkpointed or banned.")
        print("[GUARDIAN] Safer: lower the amount, split across sessions, "
              "or run off-peak.")
        if assume_yes:
            print("[GUARDIAN] --yes supplied: consent assumed (scripted mode).")
            self._log_consent(action, amount, "assumed")
            return True
        answer = input("  Type 'yes' to accept the risk: ").strip().lower()
        ok = answer == "yes"
        self._log_consent(action, amount, "granted" if ok else "denied")
        if not ok:
            print("[GUARDIAN] Operation cancelled. Smart choice.")
        return ok

    def _log_consent(self, action, amount, outcome):
        log = self.state.setdefault("consent_log", [])
        log.append({"at": datetime.now(timezone.utc).isoformat(),
                    "action": action, "amount": amount, "outcome": outcome})
        self.state["consent_log"] = log[-50:]
        self._save()

    # ---------------- preflight & status ----------------

    def preflight(self, needs_network: bool = True) -> Tuple[bool, str]:
        if not needs_network:
            return True, "offline operation"
        cool = self.cooldown_active()
        if cool:
            return False, f"cooldown active until {cool} (post-429 protection)"
        if self.budget_remaining() <= 0:
            return False, (f"daily request budget exhausted "
                           f"({self.daily_budget}/day). Resets midnight UTC.")
        return True, "ok"

    def status(self) -> Dict:
        return {
            "day": self._today(),
            "requests_today": int(self.state.get("requests_today", 0)),
            "daily_budget": self.daily_budget,
            "budget_remaining": self.budget_remaining(),
            "cooldown_until": self.state.get("cooldown_until"),
        }
