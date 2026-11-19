"""Shared fast evaluation, domain construction, and repair helpers for GA (R3) and Local Search (R4)."""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from ..schema import SCENARIO_WEIGHTS, normalize_instance, slot_to_day_hour, valid_slots


class FastContext:
    """Precomputed instance tables for fast heuristic/metaheuristic evaluation."""

    def __init__(self, instance: Dict[str, Any], scenario: str = "C"):
        self.inst = normalize_instance(instance)
        self.scenario = scenario.upper()
        self.weights = SCENARIO_WEIGHTS.get(self.scenario, SCENARIO_WEIGHTS["C"])
        meta = self.inst["metadata"]
        self.num_days = len(meta["days"])
        self.slots_per_day = len(meta["time_slots"])
        self.break_hours = set(meta["break_hours"])
        self.v_slots = valid_slots(meta)

        self.teachers = {t["id"]: t for t in self.inst["teachers"]}
        self.rooms = {r["id"]: r for r in self.inst["rooms"]}
        self.groups = {g["id"]: g for g in self.inst["groups"]}
        self.courses = {c["id"]: c for c in self.inst["courses"]}
        self.course_list = self.inst["courses"]

        # Blocked slots per teacher (including hard approved preferences)
        self.teacher_blocked: Dict[int, set[int]] = {
            tid: set(t["unavailable_slots"]) | set(t["shared_busy_slots"])
            for tid, t in self.teachers.items()
        }
        self.room_blocked: Dict[int, set[int]] = {
            rid: set(r["unavailable_slots"]) | set(r["shared_busy_slots"])
            for rid, r in self.rooms.items()
        }

        self.approved_prefs = [p for p in self.inst["preferences"] if p.get("approved", True)]
        self.soft_prefs = [p for p in self.approved_prefs if not p.get("hard", False)]

        for p in self.approved_prefs:
            if not p.get("hard", False):
                continue
            tid = p.get("teacher_id")
            if tid not in self.teacher_blocked:
                continue
            pt = p.get("type")
            if pt == "avoid_day" and p.get("day") is not None:
                d = int(p["day"])
                for h in range(self.slots_per_day):
                    self.teacher_blocked[tid].add(d * self.slots_per_day + h)
            elif pt == "avoid_time_range" and p.get("hour_start") is not None and p.get("hour_end") is not None:
                hs, he = int(p["hour_start"]), int(p["hour_end"])
                days_it = [int(p["day"])] if p.get("day") is not None else range(self.num_days)
                for d in days_it:
                    for h in range(hs, he + 1):
                        self.teacher_blocked[tid].add(d * self.slots_per_day + h)
            elif pt == "avoid_early":
                lim = int(p["hour_end"]) if p.get("hour_end") is not None else 1
                for d in range(self.num_days):
                    for h in range(0, lim + 1):
                        self.teacher_blocked[tid].add(d * self.slots_per_day + h)
            elif pt == "avoid_late":
                lim = int(p["hour_start"]) if p.get("hour_start") is not None else 14
                for d in range(self.num_days):
                    for h in range(lim, self.slots_per_day):
                        self.teacher_blocked[tid].add(d * self.slots_per_day + h)

        # Flat list of sessions: each item is (course_id, session_idx)
        self.sessions: List[Tuple[int, int]] = []
        for c in self.course_list:
            for k in range(c["weekly_sessions"]):
                self.sessions.append((c["id"], k))

        # Precompute legal slots and compatible rooms per course
        self.course_legal_slots: Dict[int, List[int]] = {}
        self.course_compat_rooms: Dict[int, List[int]] = {}
        self.course_pref_rooms: Dict[int, List[int]] = {}

        for c in self.course_list:
            cid = c["id"]
            tid = c["teacher_id"]
            t_block = self.teacher_blocked.get(tid, set())
            compat = [r["id"] for r in self.inst["rooms"] if r["capacity"] >= c["students"]]
            if not compat:
                compat = [r["id"] for r in self.inst["rooms"]]
            req_type = c.get("required_room_type", "any")
            pref = [rid for rid in compat if self.rooms[rid]["room_type"] == req_type]
            # Put preferred room type first
            ordered_rooms = pref + [rid for rid in compat if rid not in pref]
            self.course_compat_rooms[cid] = ordered_rooms
            self.course_pref_rooms[cid] = pref if pref else ordered_rooms

            l_slots = [
                s for s in self.v_slots
                if s not in t_block and any(s not in self.room_blocked[rid] for rid in ordered_rooms)
            ]
            self.course_legal_slots[cid] = l_slots if l_slots else list(self.v_slots)

        # Ideal sessions per day per course
        self.ideal_per_day: Dict[int, int] = {
            c["id"]: max(1, math.ceil(c["weekly_sessions"] / max(1, self.num_days)))
            for c in self.course_list
        }

    def chromosome_to_assignments(self, chrom: List[Tuple[int, int]]) -> List[Dict[str, Any]]:
        out = []
        for idx, (slot, rid) in enumerate(chrom):
            cid, _ = self.sessions[idx]
            c = self.courses[cid]
            out.append({
                "course_id": cid,
                "group_id": c["group_id"],
                "teacher_id": c["teacher_id"],
                "room_id": rid,
                "slot": slot,
                "start_slot": slot,
            })
        out.sort(key=lambda a: (a["slot"], a["group_id"], a["course_id"]))
        return out

    def evaluate(self, chrom: List[Tuple[int, int]]) -> Tuple[int, int]:
        """Fast (hard_violations, soft_penalty) evaluation of a chromosome."""
        hard = 0
        t_used: Dict[Tuple[int, int], int] = {}
        g_used: Dict[Tuple[int, int], int] = {}
        r_used: Dict[Tuple[int, int], int] = {}
        c_slot_used: set[Tuple[int, int]] = set()
        c_day_cnt: Counter = Counter()

        g_day_hours: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        t_day_hours: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        room_mismatch = 0

        for idx, (slot, rid) in enumerate(chrom):
            cid, _ = self.sessions[idx]
            c = self.courses[cid]
            tid = c["teacher_id"]
            gid = c["group_id"]
            day, hour = slot_to_day_hour(slot, self.slots_per_day)

            # Same course same slot is also a group & teacher conflict; tracked automatically
            if (cid, slot) in c_slot_used:
                hard += 1
            c_slot_used.add((cid, slot))

            tk = (tid, slot)
            if tk in t_used:
                hard += 1
            t_used[tk] = t_used.get(tk, 0) + 1

            gk = (gid, slot)
            if gk in g_used:
                hard += 1
            g_used[gk] = g_used.get(gk, 0) + 1

            rk = (rid, slot)
            if rk in r_used:
                hard += 1
            r_used[rk] = r_used.get(rk, 0) + 1

            if slot in self.teacher_blocked.get(tid, set()):
                hard += 1
            if slot in self.room_blocked.get(rid, set()) or hour in self.break_hours:
                hard += 1
            if c["students"] > self.rooms[rid]["capacity"]:
                hard += 1

            req = c.get("required_room_type", "any")
            if req in ("aula", "laboratorio") and self.rooms[rid]["room_type"] != req:
                room_mismatch += 1

            c_day_cnt[(cid, day)] += 1
            g_day_hours[(gid, day)].append(hour)
            t_day_hours[(tid, day)].append(hour)

        # Soft metrics
        w = self.weights
        s_idle = 0
        s_long = 0
        for (gid, _), hrs in g_day_hours.items():
            if len(hrs) > 1:
                hs = sorted(hrs)
                occ = set(hs)
                for h in range(hs[0] + 1, hs[-1]):
                    if h not in occ and h not in self.break_hours:
                        s_idle += 1
            max_dh = self.groups.get(gid, {}).get("max_daily_hours", 7)
            if len(hrs) > max_dh:
                s_long += len(hrs) - max_dh

        t_idle = 0
        t_daily_lens: Dict[int, List[int]] = defaultdict(list)
        t_all_dh: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
        for (tid, d), hrs in t_day_hours.items():
            if len(hrs) > 1:
                hs = sorted(hrs)
                occ = set(hs)
                for h in range(hs[0] + 1, hs[-1]):
                    if h not in occ and h not in self.break_hours:
                        t_idle += 1
            t_daily_lens[tid].append(len(hrs))
            for h in hrs:
                t_all_dh[tid].append((d, h))

        t_imb = 0
        for _, lens in t_daily_lens.items():
            if len(lens) > 1:
                sp = max(lens) - min(lens)
                if sp > 2:
                    t_imb += sp - 2

        c_spread = 0
        for (cid, _), cnt in c_day_cnt.items():
            ideal = self.ideal_per_day[cid]
            if cnt > ideal:
                c_spread += cnt - ideal

        pref_pen = 0
        for p in self.soft_prefs:
            tid = p.get("teacher_id")
            if tid is None:
                continue
            items = t_all_dh.get(tid, [])
            if not items:
                continue
            pt = p.get("type")
            pw = max(1, int(p.get("weight", 10)) // 5)
            v = 0
            if pt == "avoid_day" and p.get("day") is not None:
                v = sum(1 for d, _ in items if d == int(p["day"]))
            elif pt == "prefer_day" and p.get("day") is not None:
                v = 0 if any(d == int(p["day"]) for d, _ in items) else 1
            elif pt == "avoid_time_range" and p.get("hour_start") is not None and p.get("hour_end") is not None:
                hs, he = int(p["hour_start"]), int(p["hour_end"])
                pd = p.get("day")
                v = sum(1 for d, h in items if (pd is None or d == int(pd)) and hs <= h <= he)
            elif pt == "prefer_time_range" and p.get("hour_start") is not None and p.get("hour_end") is not None:
                hs, he = int(p["hour_start"]), int(p["hour_end"])
                pd = p.get("day")
                v = sum(1 for d, h in items if (pd is None or d == int(pd)) and not (hs <= h <= he))
            elif pt == "avoid_early":
                lim = int(p["hour_end"]) if p.get("hour_end") is not None else 1
                v = sum(1 for _, h in items if h <= lim)
            elif pt == "avoid_late":
                lim = int(p["hour_start"]) if p.get("hour_start") is not None else 14
                v = sum(1 for _, h in items if h >= lim)
            elif pt == "max_daily_hours" and p.get("value") is not None:
                lim = int(p["value"])
                dc = Counter(d for d, _ in items)
                v = sum(max(0, cnt - lim) for cnt in dc.values())
            if v > 0:
                pref_pen += v * pw

        soft = (
            s_idle * w["student_idle"]
            + s_long * w["student_long_day"]
            + c_spread * w["course_spread"]
            + t_idle * w["teacher_idle"]
            + t_imb * w["teacher_load_balance"]
            + room_mismatch * w["room_type_mismatch"]
            + pref_pen * w["preference_violation"]
        )
        return hard, soft

    def constructive_schedule(self, rng: random.Random) -> List[Tuple[int, int]]:
        """Randomized MRV greedy constructive heuristic (aims for 0 hard conflicts)."""
        chrom: List[Optional[Tuple[int, int]]] = [None] * len(self.sessions)
        t_busy: set[Tuple[int, int]] = set()
        g_busy: set[Tuple[int, int]] = set()
        r_busy: set[Tuple[int, int]] = set()
        c_day_cnt: Counter = Counter()

        # Order by fewest legal slots first (MRV), with slight random jitter for diversity
        order = list(range(len(self.sessions)))
        order.sort(key=lambda idx: (len(self.course_legal_slots[self.sessions[idx][0]]), rng.random()))

        for idx in order:
            cid, _ = self.sessions[idx]
            c = self.courses[cid]
            tid = c["teacher_id"]
            gid = c["group_id"]
            ideal = self.ideal_per_day[cid]

            l_slots = list(self.course_legal_slots[cid])
            rng.shuffle(l_slots)
            # Prefer days with fewer sessions of this course already
            l_slots.sort(key=lambda s: (c_day_cnt[(cid, s // self.slots_per_day)] >= ideal, c_day_cnt[(cid, s // self.slots_per_day)]))

            placed = False
            for s in l_slots:
                if (tid, s) in t_busy or (gid, s) in g_busy:
                    continue
                # Try preferred room type first, then any compatible
                for rid in self.course_compat_rooms[cid]:
                    if s in self.room_blocked[rid] or (rid, s) in r_busy:
                        continue
                    chrom[idx] = (s, rid)
                    t_busy.add((tid, s))
                    g_busy.add((gid, s))
                    r_busy.add((rid, s))
                    c_day_cnt[(cid, s // self.slots_per_day)] += 1
                    placed = True
                    break
                if placed:
                    break

            if not placed:
                # Fallback placement (will be targeted by repair)
                s = rng.choice(self.course_legal_slots[cid])
                rid = rng.choice(self.course_compat_rooms[cid])
                chrom[idx] = (s, rid)
                t_busy.add((tid, s))
                g_busy.add((gid, s))
                r_busy.add((rid, s))
                c_day_cnt[(cid, s // self.slots_per_day)] += 1

        return chrom  # type: ignore[return-value]

    def repair(self, chrom: List[Tuple[int, int]], rng: random.Random, max_passes: int = 3) -> List[Tuple[int, int]]:
        """Greedy repair operator to eliminate hard conflicts."""
        sol = list(chrom)
        for _ in range(max_passes):
            t_cnt: Counter = Counter()
            g_cnt: Counter = Counter()
            r_cnt: Counter = Counter()
            for idx, (s, rid) in enumerate(sol):
                c = self.courses[self.sessions[idx][0]]
                t_cnt[(c["teacher_id"], s)] += 1
                g_cnt[(c["group_id"], s)] += 1
                r_cnt[(rid, s)] += 1

            bad_indices = []
            for idx, (s, rid) in enumerate(sol):
                c = self.courses[self.sessions[idx][0]]
                tid, gid = c["teacher_id"], c["group_id"]
                if (
                    t_cnt[(tid, s)] > 1
                    or g_cnt[(gid, s)] > 1
                    or r_cnt[(rid, s)] > 1
                    or s in self.teacher_blocked.get(tid, set())
                    or s in self.room_blocked.get(rid, set())
                ):
                    bad_indices.append(idx)

            if not bad_indices:
                break

            rng.shuffle(bad_indices)
            fixed_any = False
            for idx in bad_indices:
                old_s, old_r = sol[idx]
                c = self.courses[self.sessions[idx][0]]
                tid, gid = c["teacher_id"], c["group_id"]

                # Temporarily remove
                t_cnt[(tid, old_s)] -= 1
                g_cnt[(gid, old_s)] -= 1
                r_cnt[(old_r, old_s)] -= 1

                l_slots = list(self.course_legal_slots[c["id"]])
                rng.shuffle(l_slots)
                found = None
                for s in l_slots:
                    if t_cnt[(tid, s)] > 0 or g_cnt[(gid, s)] > 0:
                        continue
                    for rid in self.course_compat_rooms[c["id"]]:
                        if s not in self.room_blocked[rid] and r_cnt[(rid, s)] == 0:
                            found = (s, rid)
                            break
                    if found:
                        break

                if found:
                    sol[idx] = found
                    t_cnt[(tid, found[0])] += 1
                    g_cnt[(gid, found[0])] += 1
                    r_cnt[(found[1], found[0])] += 1
                    fixed_any = True
                else:
                    # Restore
                    t_cnt[(tid, old_s)] += 1
                    g_cnt[(gid, old_s)] += 1
                    r_cnt[(old_r, old_s)] += 1

            if not fixed_any:
                break
        return sol
