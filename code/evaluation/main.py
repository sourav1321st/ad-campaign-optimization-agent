"""Read back emitted files and independently replay checks against the release tables."""

import copy
import csv
import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

here = Path(__file__).resolve().parent
code = here.parent
root = code.parent
d = root / "dataset"
sys.path.insert(0, str(code))
from main import solve


def read(p):
    with p.open(encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def write(name, lines):
    (here / name).write_text("\n".join(lines) + "\n", encoding="utf8", newline="\n")


def money(x):
    return Decimal(str(x))


def db(name):
    with sqlite3.connect(
        (d / (name + ".sqlite")).as_uri() + "?mode=ro", uri=True
    ) as con:
        con.row_factory = sqlite3.Row
        return [dict(i) for i in con.execute("select * from " + name)]


def grouped(name, k):
    result = defaultdict(list)
    for row in db(name):
        result[row[k]].append(row)
    return result


ads = {a["ad_id"]: a for a in db("ads")}
scopes = {s["scope_id"]: s for s in db("case_scopes")}
deliveries = {x["delivery_id"]: x for x in db("delivery_report")}
by_scope = grouped("ad_limits", "scope_id")
outcomes = grouped("outcome_reports", "delivery_id")
second = grouped("secondary_reports", "delivery_id")
trials = grouped("ab_tests", "delivery_id")
segments = grouped("video_segment_metrics", "delivery_id")


def latest(items, cut):
    valid = [
        x for x in items if x["reported_on"] <= cut and x.get("effective_on", "") <= cut
    ]
    if not valid:
        return {}
    return sorted(
        valid,
        key=lambda x: (
            x.get("effective_on", ""),
            x["reported_on"],
            int(x.get("report_id", x.get("limit_id", "_0")).split("_")[-1]),
        ),
    )[-1]


def check(q, out, trace):
    errors = []

    def need(truth, msg):
        if not truth:
            errors.append(msg)

    cut = q["as_of"]
    cid = q["case_id"]
    text = q["question"]
    obj = q["objective"]
    need(
        out["case_id"] == cid
        and trace["request"] == q
        and q["campaign_id"] in trace["brief"],
        "request or brief",
    )
    left = money(out["unallocated_budget_usd"])
    budget = money(q["budget_usd"])
    alloc = out["allocations_json"]
    metrics = out["decision_metrics_json"]
    refs = {a["source_id"] for a in out["evidence_refs_json"] if a.get("detail")}
    need(
        cid in refs and q["campaign_id"] in refs and out["rationale"].strip(),
        "missing explanation",
    )
    known = {cid, q["campaign_id"]} | {
        sid for sid, s in scopes.items() if s["case_id"] == cid
    }
    delivered = {
        i
        for i, x in deliveries.items()
        if scopes[x["scope_id"]]["case_id"] == cid and x["delivery_date"] <= cut
    }
    candidates = trace["candidates"]
    need(delivered == {c["x"]["delivery_id"] for c in candidates}, "retrieval coverage")
    need(
        len(metrics) == len(candidates) + sum("pooled" in c for c in candidates),
        "metric count",
    )
    for a in ads.values():
        if a["ad_source"] == "peer" and a["brand"] in text:
            known.add(a["ad_id"])
    for did in re.findall(r"delivery_\d+", text):
        x = deliveries[did]
        if x["delivery_date"] <= cut:
            known.update([did, x["scope_id"], x["ad_id"]])
            known.update(
                i["report_id"] for i in outcomes[did] if i["reported_on"] <= cut
            )
            need(did in refs, "benchmark delivery absent")
    eligible = {}
    expected_ab = defaultdict(set)
    limit = float(q["secondary_limit_pct"])
    op = q["secondary_operator"]
    for c, m in zip(candidates, metrics, strict=False):
        x = c["x"]
        did = x["delivery_id"]
        aid = x["ad_id"]
        sid = x["scope_id"]
        s = scopes[sid]
        ad = ads[aid]
        known.update([sid, did, aid])
        need(
            x == deliveries[did]
            and c["a"] == ad
            and c["s"] == s
            and s["case_id"] == cid,
            "source mismatch",
        )
        need({sid, did, aid} <= refs, "uncited delivery")
        for group, entries in c["rr"].items():
            source = {
                "outcome_reports": outcomes,
                "secondary_reports": second,
                "ab_tests": trials,
                "video_segment_metrics": segments,
            }[group]
            need(
                entries == [r for r in source[did] if r["reported_on"] <= cut],
                "snapshot coverage",
            )
            for r in entries:
                known.add(
                    r.get("report_id")
                    or r.get("segment_report_id")
                    or r.get("comparison_id")
                )
                if "arm_id" in r:
                    expected_ab[r["comparison_id"]].add(r["arm_id"])
        y = latest(
            [
                i
                for i in outcomes[did]
                if i["stage"] == "outcome"
                and i["event"] == q["success_event"]
                and not (i["measurement_definition"] or "").startswith(
                    "Operational dashboard"
                )
            ],
            cut,
        )
        z = latest(
            [i for i in second[did] if i["metric"] == q["secondary_metric"]], cut
        )
        l = latest([i for i in by_scope[sid] if i["ad_id"] == aid], cut)
        need(c["y"] == y and c["z"] == z and c["l"] == l, "wrong effective report")
        for r in (y, z, l):
            if r:
                source = r.get("report_id") or r.get("limit_id")
                known.add(source)
                need(source in refs, "uncited decision record")
        need(
            m["ad_variant_id"] == aid
            and m["scope"]["scope_id"] == sid
            and m["delivery_id"] == did,
            "metric attribution",
        )
        n = y.get("count")
        cost = x["spend_usd"]
        u = z.get("numerator")
        v = z.get("denominator")
        p = m["primary"]
        sec = m["secondary"]
        need(m["qualifying_outcomes"] == n and cost == m["spend_usd"], "spend or count")
        need(
            sec["name"] == q["secondary_metric"]
            and sec["operator"] == op
            and sec["limit"] == limit
            and sec["numerator"] == u
            and sec["denominator"] == v,
            "secondary inputs",
        )
        rate = 100 * u / v if u != None and v else None
        need(
            sec["value"] == (round(rate, 2) if rate != None else None), "secondary rate"
        )
        status = (
            "unavailable"
            if not z
            else "pending"
            if u == None
            else "partial_window"
            if (z["settles_on"] or "") > cut
            else "confirmed"
            if v
            else "unavailable"
        )
        ok = (
            (rate <= limit if op == "<=" else rate >= limit)
            if status == "confirmed"
            else None
        )
        audit = re.search(r"records (\d+) misroutes among the (\d+)", text)
        if audit and status == "pending":
            high = int(audit[1]) + v - int(audit[2])
            ok = 100 * high / v <= limit
            status = "partial_window"
            need(
                sec.get("worst_case_pct") == 100 * high / v
                and sec.get("best_case_pct") == 100 * int(audit[1]) / v,
                "uncertainty bounds",
            )
        need(sec["status"] == status and sec["meets_limit"] is ok, "guardrail decision")
        block = any(
            w in l.get("reason", "")
            for w in ["Signed indivisible", "Signed account finance"]
        )
        projected = (
            math.floor(money(l["max_spend_usd"]) * n / money(cost))
            if block and n != None
            else None
        )
        value = n if projected == None else projected
        if obj == "cost_per_outcome":
            value = round(cost / n, 2) if n else None
        if obj == "net_value" and n != None:
            amount = re.search(
                r"Contribution is \$([0-9.]+)", l.get("reason", "")
            ) or re.search(
                r"\$([\d.]+) (?:per qualifying unit )?for " + aid + r"\b", text
            )
            unit = money(amount[1] if amount else q["outcome_value_usd"] or 0)
            value = (
                float(
                    round(
                        (unit - money(q["incentive_cost_usd"] or 0)) * value
                        - money(l["max_spend_usd"] if block else cost),
                        2,
                    )
                )
                if unit
                else None
            )
        need(p["name"] == obj and p["value"] == value, "primary calculation")
        pstatus = (
            "unavailable"
            if not y
            else "pending"
            if n == None
            else "partial_window"
            if (y["settles_on"] or "") > cut
            else "unavailable"
            if value == None
            else "projected"
            if block
            else "confirmed"
        )
        need(p["status"] == pstatus, "settlement status")
        if block:
            need(p.get("projected_outcomes") == projected, "projection")
        if "Require zero live-mode" in text:
            extra = latest(
                [i for i in second[did] if i["metric"] == "live_mode_misrouting_rate"],
                cut,
            )
            if extra.get("numerator") != 0:
                ok = False
        if "pooled" in c:
            pooled = next(
                (
                    h
                    for h in metrics
                    if h.get("delivery_ids") == c["pooled"]["delivery_ids"]
                ),
                {},
            )
            need(bool(pooled), "missing pool")
            if pooled:
                parts = [
                    j
                    for j in candidates
                    if j["x"]["delivery_id"] in pooled["delivery_ids"]
                ]
                total = sum(j["y"]["count"] for j in parts)
                spend = sum(j["x"]["spend_usd"] for j in parts)
                num = sum(j["z"]["numerator"] for j in parts)
                den = sum(j["z"]["denominator"] for j in parts)
                ok = 100 * num <= den * limit
                need(
                    pooled["qualifying_outcomes"] == total
                    and pooled["primary"]["value"] == round(spend / total, 2)
                    and pooled["secondary"]["value"] == round(100 * num / den, 2)
                    and pooled["secondary"]["meets_limit"] == ok,
                    "pooled arithmetic",
                )
        if (
            s["eligible"]
            and ad["ad_source"] == "campaign"
            and ad["campaign_id"] == q["campaign_id"]
            and ok
            and value
            and value > 0
            and pstatus in ("confirmed", "projected")
            and not c["why"]
        ):
            cap = l.get("max_spend_usd")
            if cap == None:
                cap = budget
            if l.get("remaining_capacity") != None:
                cap = min(money(cap), money(cost) * l["remaining_capacity"] / n)
            eligible[(sid, aid)] = (money(cap), block, c)
    need(refs <= known, "unknown or unavailable citation " + str(refs - known))
    used = Counter()
    pairs = set()
    spent = Decimal(0)
    for a in alloc:
        sid = a["scope"]["scope_id"]
        aid = a["ad_variant_id"]
        amt = money(a["allocation_usd"])
        key = (sid, aid)
        need(
            amt > 0 and amt == amt.quantize(Decimal(".01")) and key not in pairs,
            "bad amount or duplicate",
        )
        pairs.add(key)
        used[sid] += amt
        spent += amt
        need(key in eligible, "ineligible spend")
        if key in eligible:
            cap, block, c = eligible[key]
            need(
                amt <= cap and (not block or (amt == cap and len(alloc) == 1)),
                "ad limit or block",
            )
            need(amt * 100 == c.get("plan"), "allocation differs from trace")
            minimum = re.search(r"at least (\d+) confirmed", text)
            if minimum:
                need(c["y"]["count"] >= int(minimum[1]), "evidence threshold")
            if "must run in full" in text:
                need("Sambhajinagar" not in c["cue"], "wrong store")
            if c.get("required"):
                need(c["required"] in c["cue"].lower(), "missing creative cue")
            if c["a"].get("media_path"):
                need(
                    any(
                        c["a"]["ad_id"] == r["source_id"] and c["cue"] in r["detail"]
                        for r in out["evidence_refs_json"]
                    ),
                    "missing media support",
                )
    for sid, amt in used.items():
        scope_cap = scopes.get(sid, {}).get("max_spend_usd")
        if scope_cap != None:
            need(amt <= money(scope_cap), "scope cap")
    need(spent + left == budget and left >= 0, "budget mismatch")
    shared = sorted(
        (dt, money(p))
        for dt, p in re.findall(
            r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", text
        )
        if dt <= cut
    )
    if shared:
        need(spent <= shared[-1][1], "shared cap")
    reviewed = [c for c in candidates if c.get("required") and c["s"]["eligible"]]
    if reviewed:
        need(
            any(not any("placement requires" in w for w in c["why"]) for c in reviewed),
            "unresolved placement cue",
        )
        need(bool(out["creative_recommendations_json"]), "missing placement advice")
    if "fixed booking options" in text:
        singles = re.findall(
            r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected",
            text,
        )
        prices = {
            (x[1], x[2]): tuple(map(int, (x[0], x[3], x[4], x[5]))) for x in singles
        }
        for a in alloc:
            city = scopes.get(a["scope"]["scope_id"], {}).get("region")
            key = (a["ad_variant_id"], city)
            quoted = prices.get(key)
            if not quoted:
                errors.append("unknown quoted option")
                continue
            row = next(
                (
                    m
                    for m in metrics
                    if m["scope"] == a["scope"]
                    and m["ad_variant_id"] == a["ad_variant_id"]
                ),
                {},
            )
            forecast = row.get("forecast", {})
            if a["allocation_usd"] == quoted[0]:
                need(
                    tuple(
                        forecast.get(k)
                        for k in ("qualifying_outcomes", "installs", "uninstalls")
                    )
                    == quoted[1:],
                    "quote counts",
                )
            else:
                need(
                    f"{a['allocation_usd']:g} on {city} {key[0]} for {forecast.get('qualifying_outcomes')}"
                    in text,
                    "bundle booking",
                )
        forecasts = [m["forecast"] for m in metrics if "forecast" in m]
        need(
            len(forecasts) == len(alloc)
            and sum(i["uninstalls"] for i in forecasts) * 100
            <= limit * sum(i["installs"] for i in forecasts),
            "aggregate forecast",
        )
        market_cap = re.search(r"(\d+)% uninstall cap in every", text)
        if market_cap:
            need(
                all(
                    i["uninstalls"] * 100 <= int(market_cap[1]) * i["installs"]
                    for i in forecasts
                ),
                "local forecast",
            )
    elif eligible:
        ranking = sorted(eligible.items(), key=lambda x: -x[1][2]["score"])
        if any(val[1] for key, val in ranking):
            need(len(pairs) == 1 and ranking[0][0] in pairs, "block objective")
        else:
            residual = min(budget, shared[-1][1] if shared else budget)
            market = Counter()
            best = 0
            for (sid, _aid), (cap, _block, c) in ranking:
                room = scopes[sid]["max_spend_usd"]
                take = min(
                    residual,
                    cap,
                    (money(room) if room != None else budget) - market[sid],
                )
                best += float(take) * c["score"]
                residual -= take
                market[sid] += take
            actual = sum(
                float(a["allocation_usd"])
                * eligible.get(
                    (a["scope"]["scope_id"], a["ad_variant_id"]), (0, 0, {"score": 0})
                )[2]["score"]
                for a in alloc
            )
            need(abs(actual - best) < 0.001, "allocation efficiency")
    analyzed = {}
    for t in out["comparisons_json"]:
        need(
            all(
                isinstance(t[k], list)
                and t[k]
                and all(isinstance(i, str) for i in t[k])
                for k in ("varied", "arms", "held_fixed")
            ),
            "test design",
        )
        if t["status"] == "analyzed":
            tid = t["comparison_id"]
            analyzed[tid] = set(t["arms"])
            need(
                tid in refs and all(a in t["finding"] for a in t["arms"]),
                "comparison evidence",
            )
            for c in candidates:
                if any(b["comparison_id"] == tid for b in c["rr"]["ab_tests"]):
                    need(c["x"]["delivery_id"] in t["finding"], "missing test delivery")
        else:
            need(
                t["status"] == "proposed"
                and t["comparison_id"] == None
                and q["secondary_metric"] in t["decision_rule"]
                and obj in t["decision_rule"],
                "switch rule",
            )
            if "estimated_cost_usd" in t:
                cost = money(t["estimated_cost_usd"])
                need(
                    left == money(t["available_for_test_usd"])
                    and t["fits_budget"] == (cost <= left),
                    "experiment budget",
                )
                price = re.search(r"\$(\d+) of media per arm", text)
                fee = re.search(r"one-time \$(\d+)", text)
                if price:
                    need(
                        cost == 2 * int(price[1]) + (int(fee[1]) if fee else 0),
                        "experiment price",
                    )
                if "deadline" in t:
                    from datetime import date, timedelta

                    due = date.fromisoformat(t["start_date"]) + timedelta(
                        days=math.ceil(t["sample_per_arm"] / t["daily_per_arm"])
                        + t["review_days"]
                    )
                    need(
                        str(due) == t["result_date"]
                        and (str(due) <= t["deadline"]) == t["fits_deadline"],
                        "report timing",
                    )
    need(analyzed == expected_ab, "completed tests")
    proposals = [a for a in out["comparisons_json"] if a["status"] == "proposed"]
    if any(
        w in text
        for w in (
            "follow-up A/B",
            "per arm",
            "draft creative question",
            "Placement approval requires",
        )
    ):
        need(len(proposals) == 1, "requested comparison")
    if "settled count of zero" in text:
        target = next(
            c for c in candidates if c["s"]["eligible"] and c["a"]["ad_id"] in text
        )
        need(
            bool(proposals) == (target["y"].get("count") == 0), "conditional zero test"
        )
    if "per arm" in text or any(
        "day zero" in c["l"].get("reason", "") for c in candidates
    ):
        need(any("estimated_cost_usd" in p for p in proposals), "missing test estimate")
    for r in out["creative_recommendations_json"]:
        need(
            bool(r["reference"] and r["proposed_change"])
            and (r["ad_variant_id"] == None or r["ad_variant_id"] in refs),
            "creative grounding",
        )
    return errors


def samples():
    expected = {g["case_id"]: g for g in read(d / "sample_output.csv")}
    results = []
    for q in read(d / "sample_marketing_requests.csv"):
        pred, _ = solve(q)
        gold = expected[q["case_id"]]

        def allocations(entries):
            return sorted(
                (a["ad_variant_id"], a["scope"]["scope_id"], money(a["allocation_usd"]))
                for a in entries
            )

        same = allocations(pred["allocations_json"]) == allocations(
            json.loads(gold["allocations_json"])
        ) and money(pred["unallocated_budget_usd"]) == money(
            gold["unallocated_budget_usd"]
        )

        def matches(e, pred=pred):
            return any(
                all(m[k] == e[k] for k in ("ad_variant_id", "scope"))
                and all(
                    all(m[k].get(f) == v for f, v in e[k].items())
                    for k in ("primary", "secondary")
                )
                for m in pred["decision_metrics_json"]
            )

        metrics = all(matches(e) for e in json.loads(gold["decision_metrics_json"]))
        tests = Counter(i["status"] for i in pred["comparisons_json"]) == Counter(
            i["status"] for i in json.loads(gold["comparisons_json"])
        )
        creative = bool(pred["creative_recommendations_json"]) == bool(
            json.loads(gold["creative_recommendations_json"])
        )
        results.append((q["case_id"], same, metrics, tests, creative))
    return results


def main():
    fp = root / "output.csv"
    data = fp.read_bytes()
    assert (
        b"\r" not in data
        and data.splitlines()[0] == (d / "output.csv").read_bytes().splitlines()[0]
    )
    manifest = json.loads((code / "assets.json").read_text())
    assert all(
        hashlib.sha256((d / p).read_bytes()).hexdigest() == obs["sha256"]
        for p, obs in manifest.items()
    )
    requests = read(d / "marketing_requests.csv")
    records = read(fp)
    traces = [
        json.loads(x)
        for x in (here / "traces.jsonl").read_text(encoding="utf8").splitlines()
    ]
    assert (
        len(records)
        == len(requests)
        == len(traces)
        == len(set(r["case_id"] for r in requests))
        == 500
    )
    verdicts = []
    faults = []
    mutations = {}
    for q, out, tr in zip(requests, records, traces, strict=True):
        assert set(out) == set(tr["decision"])
        for k, t in list(out.items()):
            if k.endswith("_json"):
                assert "\n" not in t and "\r" not in t
                out[k] = json.loads(t)
                assert isinstance(out[k], list) and all(
                    isinstance(a, dict) for a in out[k]
                )
        out["unallocated_budget_usd"] = float(out["unallocated_budget_usd"])
        errors = check(q, out, tr)
        if tr["decision"] != out:
            errors.append("trace mismatch")
        if errors:
            faults.append((q["case_id"], errors))
        if out["allocations_json"] and not mutations:
            for label, edit in [
                (
                    "overspend",
                    lambda a: a["allocations_json"][0].update(allocation_usd=999999),
                ),
                (
                    "wrong ad",
                    lambda a: a["allocations_json"][0].update(ad_variant_id="invalid"),
                ),
                (
                    "bad rate",
                    lambda a: a["decision_metrics_json"][0]["secondary"].update(
                        value=-30
                    ),
                ),
                (
                    "wrong primary",
                    lambda a: a["decision_metrics_json"][0]["primary"].update(
                        value=9999999
                    ),
                ),
                (
                    "unsupported citation",
                    lambda a: a["evidence_refs_json"].append(
                        dict(source_id="fiction", detail="fake")
                    ),
                ),
                ("missing metrics", lambda a: a.update(decision_metrics_json=[])),
                (
                    "dropped allocations",
                    lambda a, q=q: a.update(
                        allocations_json=[],
                        unallocated_budget_usd=float(q["budget_usd"]),
                    ),
                ),
            ]:
                bad = copy.deepcopy(out)
                edit(bad)
                mutations[label] = bool(check(q, bad, tr))
        reason = (
            "; ".join(errors)
            if errors
            else f"{len(tr['candidates'])} deliveries checked through {q['as_of']}, {len(out['comparisons_json'])} comparisons. Verified {q['objective']}, {q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%, limits and USD {out['unallocated_budget_usd']:g} residual. "
            + out["rationale"]
        )
        verdicts.append(
            f"- {q['case_id']} **{'FAIL' if errors else 'PASS'}** "
            + reason.replace("\n", " ")
        )
        if "cutoff leakage" not in mutations:
            old = copy.deepcopy(tr)
            old["candidates"][0]["rr"]["outcome_reports"][0]["reported_on"] = (
                "2099-12-31"
            )
            mutations["cutoff leakage"] = bool(check(q, out, old))
        if "missing arm" not in mutations and any(
            t["status"] == "analyzed" for t in out["comparisons_json"]
        ):
            bad = copy.deepcopy(out)
            bad["comparisons_json"] = []
            mutations["missing arm"] = bool(check(q, bad, tr))
        if "test cost" not in mutations and "per arm" in q["question"]:
            bad = copy.deepcopy(out)
            bad["comparisons_json"][-1]["estimated_cost_usd"] = 0
            mutations["test cost"] = bool(check(q, bad, tr))
    stats = samples()
    totals = [sum(r[k] for r in stats) for k in range(1, 5)]
    summary = [
        "# Evaluation",
        "",
        f"{len(records) - len(faults)}/{len(records)} scored plans passed local checks. These verdicts do not predict a HackerRank score.",
        "",
        "The evaluator opens fresh read-only data connections, reads the actual output and traces, checks record selection, metric arithmetic, eligibility, citations, caps, budget conservation, arm coverage and proposed test feasibility. It compares the LP result with a greedy bound using traced eligibility and scores. Creative intent, visual interpretation and the accuracy of prose require judgment. These checks do not independently establish those claims.",
        "",
        "## Negative controls",
        "",
        ", ".join(k + (" rejected" if v else " MISSED") for k, v in mutations.items()),
        "",
        "## Sample comparison",
        "",
        f"Of 37 worked examples, {totals[0]} matched allocations and remainder exactly, {totals[1]} matched all worked primary and secondary fields, {totals[2]} matched comparison status counts and {totals[3]} matched creative presence. Wording and citations are not graded by these sample matches.",
        "",
        "|Sample|Allocation|Metrics|Test types|Creative present/absent|",
        "|---|---|---|---|---|",
    ]
    write(
        "evaluation.md",
        summary
        + ["|" + "|".join(map(str, r)) + "|" for r in stats]
        + ["", "## Scored verdicts", ""]
        + verdicts,
    )
    write(
        "usage_report.md",
        [
            "# Final run usage",
            "",
            f"Output SHA-256 `{hashlib.sha256(data).hexdigest()}`",
            "",
            f"{len(records)} scored requests. The Python inference path uses SQLite retrieval, deterministic language and media rules, cached visual observations and SciPy optimization. No model endpoint or local generative model is called.",
            "",
            "|Provider / model|Calls|Input tokens|Output tokens|Total tokens|Tokens/request|Estimated USD|USD/request|",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
            "|None (all providers combined)|0|0|0|0|0|0.00|0.00|",
            "",
            "Codex assisted development, including interpretation of extracted video frames and image contact sheets. That work preceded the scored execution. Development token and subscription costs are unavailable and excluded. Local electricity and hardware costs are not estimated.",
        ],
    )
    print(
        "Sample checks",
        totals,
        "Rejected mutations",
        sum(mutations.values()),
        "Failures",
        len(faults),
        faults[:6],
    )
    assert all(mutations.values()) and not faults


if __name__ == "__main__":
    main()
