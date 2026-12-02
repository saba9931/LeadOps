"""Routing (ANL-09): city, active status, capacity, fallback with a reason, CA partner flag, 30-minute clock.
City is used here only for routing (L7). Language is NOT used: the lead data has none (an open question we put to the client)."""
from __future__ import annotations
import json
from datetime import datetime, timedelta, date
from pathlib import Path
from .schema import LeadClean, ScoreOut, RouteOut

REPS = json.load(open(Path(__file__).resolve().parent.parent / "config" / "reps.json", encoding="utf-8"))["reps"]
OPEN, CLOSE = (9, 30), (18, 30)           # L11: 9:30 to 18:30, Monday to Saturday
PARTNER_SOURCE = "CA partner referral"
DEMO_READY = {"Demo requested"}           # assumption: field executives take only leads that asked for a demo

def _is_open_day(d: date) -> bool: return d.weekday() != 6
def _open_at(d: date) -> datetime: return datetime(d.year, d.month, d.day, *OPEN)
def _close_at(d: date) -> datetime: return datetime(d.year, d.month, d.day, *CLOSE)

def next_working_time(t: datetime) -> datetime:
    """The first moment at or after t that is inside working hours."""
    while True:
        if not _is_open_day(t.date()) or t >= _close_at(t.date()):
            t = _open_at(t.date() + timedelta(days=1)); continue
        return max(t, _open_at(t.date()))

def add_working_minutes(t: datetime, minutes: int) -> datetime:
    t = next_working_time(t)
    while minutes > 0:
        left = (_close_at(t.date()) - t).total_seconds() / 60
        if minutes <= left: return t + timedelta(minutes=minutes)
        minutes -= left; t = next_working_time(_close_at(t.date()))
    return t

class Router:
    def __init__(self, reps=None):
        self.reps = {r["id"]: r for r in (reps or REPS)}
        self.used: dict[tuple[str, date], int] = {}

    HOT_RESERVE = 3   # the last 3 slots of an inside rep are kept for Hot leads, so a busy day cannot crowd them out
    def _left(self, rid: str, day: date, hot: bool = True) -> int:
        keep = 0 if hot or self.reps[rid]["role"] != "inside" else self.HOT_RESERVE
        return self.reps[rid]["capacity"] - self.used.get((rid, day), 0) - keep
    def _active(self, rid: str) -> bool: return self.reps[rid]["status"] == "Active"
    def _take(self, rid: str, day: date): self.used[(rid, day)] = self.used.get((rid, day), 0) + 1
    def _by_city(self, city: str, role: str) -> list[str]:
        return [i for i, r in self.reps.items() if r["role"] == role and city in r["cities"]]

    def route(self, clean: LeadClean, score: ScoreOut | None, city: str, source: str, asked_for: str | None, arrived: datetime) -> RouteOut:
        out = RouteOut(lead_id=clean.lead_id, rep_id=None, route_type="manager_queue")
        if clean.status == "diverted_to_support":
            out.route_type = "support"; out.fallback_reason = clean.status_reason; return out
        if clean.status != "ok":
            out.route_type = "manager_queue"; out.fallback_reason = f"Not routed to sales: {clean.status}."; return out
        day, hot = arrived.date(), bool(score and score.band == "hot")
        out.partner_flag = source == PARTNER_SOURCE
        if hot:
            out.clock_start = next_working_time(arrived).isoformat()
            out.clock_due = add_working_minutes(arrived, 30).isoformat()
        why = []
        # 1. first choice: the inside rep for this city, active, with room today
        for rid in self._by_city(city, "inside"):
            if self._active(rid) and self._left(rid, day, hot) > 0:
                self._take(rid, day); out.rep_id, out.route_type = rid, "first_choice"; break
            why.append(f"{self.reps[rid]['name']} is " + ("on leave" if not self._active(rid) else "full today") + ".")
        else:
            if not self._by_city(city, "inside"): why.append(f"No inside rep covers {city}.")
        # 2. fallback: a field executive for this city if the lead asked for a demo, then the inside rep with most room
        if out.rep_id is None:
            if asked_for in DEMO_READY:
                for rid in self._by_city(city, "field"):
                    if self._active(rid) and self._left(rid, day, hot) > 0:
                        self._take(rid, day); out.rep_id, out.route_type = rid, "fallback"
                        why.append(f"Lead asked for a demo, so {self.reps[rid]['name']} (field) takes it."); break
            if out.rep_id is None:
                cands = [i for i, r in self.reps.items() if r["role"] == "inside" and self._active(i) and self._left(i, day, hot) > 0]
                if cands:
                    rid = max(cands, key=lambda i: self._left(i, day, hot)); self._take(rid, day)
                    out.rep_id, out.route_type = rid, "fallback"
                    why.append(f"Passed to {self.reps[rid]['name']}, the inside rep with most room today.")
        # 3. last resort: manager queue
        if out.rep_id is None:
            out.route_type = "manager_queue"; why.append("No rep has room today. Goes to the sales manager's queue.")
        out.fallback_reason = " ".join(why)
        out.alert_manager = hot and out.route_type != "first_choice"
        if out.partner_flag: out.fallback_reason = (out.fallback_reason + " CA partner lead: report to the partner manager.").strip()
        return out
