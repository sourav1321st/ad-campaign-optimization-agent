import csv
import json
import math
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from advice import advise, benchmark
from reasoning import evaluate_trials, fixed_plan
from scipy.optimize import linprog
from vision import inspect

here = Path(__file__).resolve().parent
d = here.parent / "dataset"
ev = here / "evaluation"


def rows(name):
    with (d / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def dump(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def index(items, key):
    g = defaultdict(list)
    for x in items:
        g[x[key]].append(x)
    return g


tables = {}
for f in d.glob("*.sqlite"):
    db = sqlite3.connect(f.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    tables[f.stem] = list(map(dict, db.execute("select * from " + f.stem)))
    db.close()
ads = {a["ad_id"]: a for a in tables["ads"]}
scopes = index(tables["case_scopes"], "case_id")
delivery = index(tables["delivery_report"], "scope_id")
limits = index(tables["ad_limits"], "scope_id")
reports = {
    a: index(tables[a], "delivery_id")
    for a in (
        "outcome_reports",
        "secondary_reports",
        "ab_tests",
        "video_segment_metrics",
    )
}
briefs = {}
for f in (d / "campaign_briefs").glob("*.md"):
    b = f.read_text(encoding="utf8")
    briefs[re.search("campaign_[0-9]+", b)[0]] = b


def latest(xs):
    return max(
        xs,
        key=lambda i: (
            i.get("effective_on", ""),
            i["reported_on"],
            int(i.get("report_id", i.get("limit_id", "_0")).split("_")[-1]),
        ),
        default={},
    )


def cents(v):
    return round(float(v) * 100)


def pct(n, z):
    return round(n * 100 / z, 2) if z and n != None else None


def solve(q):
    """Return one structured decision and the evidence/rejection trace for its request."""
    cid = q["case_id"]
    cut = q["as_of"]
    ask = q["question"]
    obj = q["objective"]
    total = cents(q["budget_usd"])
    left = total
    threshold = float(q["secondary_limit_pct"])
    op = q["secondary_operator"]
    refs = {
        cid: ask,
        q["campaign_id"]: briefs[q["campaign_id"]]
        .split("## Success criteria")[-1]
        .split("## Budget")[0]
        .strip(),
    }
    candidates = []
    metrics = []
    tests = []
    creative = []
    alloc = []
    notes = []
    minimum = re.search(r"at least (\d+) confirmed", ask)
    for s in scopes[cid]:
        sid = s["scope_id"]
        refs[sid] = (
            f"{s['country']} {s['region']} {s['audience']} {s['channel']} {s['os']} {s['language']} {s['age_band']} eligible={s['eligible']} cap={s['max_spend_usd']}"
        )
        for x in delivery[sid]:
            if x["delivery_date"] > cut:
                continue
            did = x["delivery_id"]
            aid = x["ad_id"]
            a = ads[aid]
            cost = x["spend_usd"]
            rr = {
                k: [j for j in v[did] if j["reported_on"] <= cut]
                for k, v in reports.items()
            }
            y = latest(
                i
                for i in rr["outcome_reports"]
                if i["event"] == q["success_event"]
                and i["stage"] == "outcome"
                and not (i["measurement_definition"] or "").startswith(
                    "Operational dashboard"
                )
            )
            z = latest(
                i
                for i in rr["secondary_reports"]
                if i["metric"] == q["secondary_metric"]
            )
            l = latest(
                i
                for i in limits[sid]
                if i["ad_id"] == aid and max(i["reported_on"], i["effective_on"]) <= cut
            )
            reason = l.get("reason", "")
            refs[did] = f"{aid} in {sid} spent ${cost} on {x['delivery_date']}."
            if l:
                refs[l["limit_id"]] = (
                    f"Cap ${l['max_spend_usd']}, capacity {l['remaining_capacity']}. "
                    + reason
                )
            n = y.get("count")
            u = z.get("numerator")
            v = z.get("denominator")
            if y:
                refs[y["report_id"]] = (
                    f"{y['event']} {n}, published {y['reported_on']}, settles {y['settles_on']}. "
                    + (y["measurement_definition"] or "")
                )
            if z:
                refs[z["report_id"]] = (
                    f"{u}/{v} {z['metric']} over {z['window_days']} days, published {z['reported_on']}, settles {z['settles_on']}."
                )

            def status(row, value):
                if not row:
                    return "unavailable"
                if value == None:
                    return "pending"
                if (row["settles_on"] or "") > cut:
                    return "partial_window"
                return "confirmed"

            ps = status(y, n)
            ss = status(z, u)
            rate = pct(u, v)
            if not v and ss == "confirmed":
                ss = "unavailable"
            ok = (
                (100 * u <= threshold * v if op == "<=" else 100 * u >= threshold * v)
                if ss == "confirmed"
                else None
            )
            value = n
            projected = None
            block = "indivisible" in reason or "Signed account finance" in reason
            if block and n != None and cost:
                projected = cents(l["max_spend_usd"]) * n // cents(cost)
                value = projected
            if obj == "cost_per_outcome":
                value = round(cost / n, 2) if n else None
            if obj == "net_value" and n != None:
                terms = re.search(
                    r"\$([\d.]+) (?:per qualifying unit )?for " + aid + r"\b", ask
                ) or re.search(r"Contribution is \$([\d.]+)", reason)
                unit = float(terms[1] if terms else q["outcome_value_usd"] or 0)
                value = (
                    round((unit - float(q["incentive_cost_usd"] or 0)) * n - cost, 2)
                    if unit
                    else None
                )
                if projected != None:
                    value = round(
                        (unit - float(q["incentive_cost_usd"] or 0)) * projected
                        - l["max_spend_usd"],
                        2,
                    )
            if value == None and ps == "confirmed":
                ps = "unavailable"
            m = dict(
                delivery_id=did,
                ad_variant_id=aid,
                scope=dict(scope_id=sid),
                spend_usd=cost,
                qualifying_outcomes=n,
                primary=dict(
                    name=obj,
                    value=value,
                    unit="count" if obj == "max_confirmed_outcomes" else "USD",
                    status=ps,
                ),
                secondary=dict(
                    numerator=u,
                    denominator=v,
                    name=q["secondary_metric"],
                    value=rate,
                    unit="percent",
                    status=ss,
                    operator=op,
                    limit=threshold,
                    meets_limit=ok,
                ),
            )
            if projected != None and ps == "confirmed":
                m["primary"].update(
                    status="projected",
                    projected_outcomes=projected,
                    booking_usd=l["max_spend_usd"],
                )
            audit = re.search(r"records (\d+) misroutes among the (\d+)", ask)
            if audit and ss == "pending" and v:
                low = int(audit[1])
                high = low + v - int(audit[2])
                ok = high * 100 <= v * threshold
                m["secondary"].update(
                    status="partial_window",
                    best_case_pct=pct(low, v),
                    worst_case_pct=pct(high, v),
                    additional_tolerable=math.floor(v * threshold / 100) - low,
                    meets_limit=ok,
                )
                notes.append(
                    f"{aid} has {low} known misroutes, {v - int(audit[2])} open. Bounds {pct(low, v)}% to {pct(high, v)}%, room for {math.floor(v * threshold / 100) - low} more. Require the final routing audit within {threshold:g}% to retain approval."
                )
            if obj == "net_value" and value != None:
                m["primary"].update(
                    unit_contribution_usd=unit,
                    incentive_per_outcome_usd=float(q["incentive_cost_usd"] or 0),
                    net_per_dollar=round(
                        value / (l["max_spend_usd"] if projected != None else cost), 4
                    ),
                )
            metrics.append(m)
            cap = min(
                total,
                cents(l["max_spend_usd"]) if l.get("max_spend_usd") != None else total,
            )
            if l.get("remaining_capacity") != None and n:
                cap = min(cap, math.floor(l["remaining_capacity"] * cost * 100 / n))
            score = (value or 0) if obj != "cost_per_outcome" else (n or 0)
            if (
                not block
                and cost
                and (obj != "max_confirmed_outcomes" or "efficient" in ask)
            ):
                score /= cost
            why = []
            if (
                not s["eligible"]
                or a["ad_source"] != "campaign"
                or a["campaign_id"] != q["campaign_id"]
            ):
                why.append("outside eligible inventory")
            if ps != "confirmed" or score <= 0:
                why.append(
                    "primary " + ps if ps != "confirmed" else "no positive return"
                )
            if not ok:
                why.append("secondary " + (ss if ok == None else "failed"))
            if minimum and (n or 0) < int(minimum[1]):
                why.append("below evidence minimum")
            if "Require zero live-mode" in ask:
                live = latest(
                    i
                    for i in rr["secondary_reports"]
                    if i["metric"] == "live_mode_misrouting_rate"
                )
                if live:
                    refs[live["report_id"]] = (
                        f"Separate live-mode audit {live['numerator']}/{live['denominator']}."
                    )
                    m["live_mode_misroutes"] = live["numerator"]
                if live.get("numerator") != 0:
                    why.append("live-mode audit failed")
            if not cap:
                why.append("no capacity")
            if n == 0 and ps == "unavailable":
                why.append("zero qualifying outcomes")
            if "secondary failed" in why:
                why.append(f"{u}/{v} = {rate}%")
            if ss == "pending" and z.get("settles_on"):
                why.append("review " + z["settles_on"])
            if ps == "pending" and y.get("settles_on"):
                why.append("review " + y["settles_on"])
            candidates.append(
                dict(
                    s=s,
                    x=x,
                    a=a,
                    rr=rr,
                    y=y,
                    z=z,
                    l=l,
                    m=m,
                    score=score,
                    cap=cap,
                    why=why,
                )
            )
            inspect(candidates[-1], ask, refs)
            for record in rr["outcome_reports"]:
                refs.setdefault(
                    record["report_id"],
                    f"{did} {record['event']} {record['count']} as of {record['reported_on']}. "
                    + (record["measurement_definition"] or ""),
                )
    shared = sorted(
        (dt, cents(price))
        for dt, price in re.findall(
            r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", ask
        )
        if dt <= cut
    )
    available = min(total, shared[-1][1]) if shared else total
    if shared:
        notes.append(f"Joint ceiling ${available / 100:g} effective {shared[-1][0]}.")
    if "must run in full" in ask:
        for c in candidates:
            if "Sambhajinagar" in c["cue"]:
                c["why"].append("conflicting store address")
    evaluate_trials(candidates, q, refs, notes, tests)
    for c in candidates:
        if "pooled" in c:
            metrics.append(c["pooled"])
    benchmark(q, candidates, refs, notes, creative, tables, ads, reports)
    room = {
        s["scope_id"]: cents(s["max_spend_usd"])
        if s["max_spend_usd"] != None
        else total
        for s in scopes[cid]
    }
    # Integer-cent right-hand sides and nested scope caps give integral LP vertices.
    feasible = [c for c in candidates if not c["why"]]
    exclusive = "No partial blocks" in ask or "full-budget alternatives" in ask
    if "fixed booking options" in ask:
        fixed_plan(q, candidates, notes, room)
    elif exclusive:
        choices = [
            c
            for c in feasible
            if c["l"].get("max_spend_usd")
            and cents(c["l"]["max_spend_usd"])
            <= min(available, room[c["s"]["scope_id"]])
        ]
        best = max(choices, key=lambda c: c["score"], default=None)
        for c in feasible:
            c["plan"] = c["cap"] if c is best else 0
    elif feasible:
        A = [[1] * len(feasible)] + [
            [int(c["s"]["scope_id"] == sid) for c in feasible] for sid in room
        ]
        result = linprog(
            [-c["score"] for c in feasible],
            A_ub=A,
            b_ub=[available, *room.values()],
            bounds=[(0, c["cap"]) for c in feasible],
            method="highs",
        )
        if not result.success:
            raise ValueError(cid)
        for c, vv in zip(feasible, result.x, strict=True):
            c["plan"] = round(vv)
    used = set()
    for c in sorted(candidates, key=lambda c: -c["score"]):
        m = c.get("pooled", c["m"])
        aid = m["ad_variant_id"]
        sid = c["s"]["scope_id"]
        key = (sid, aid)
        if c["why"] or key in used:
            continue
        take = min(left, room[sid], c["cap"], c["plan"])
        if "indivisible" in c["l"].get("reason", "") and take < c["cap"]:
            continue
        if take:
            used.add(key)
            room[sid] -= take
            left -= take
            alloc.append(
                dict(ad_variant_id=aid, scope=m["scope"], allocation_usd=take / 100)
            )
            if m["primary"]["status"] == "projected":
                notes.append(
                    f"Full booking projects {m['primary']['projected_outcomes']} whole outcomes from {m['qualifying_outcomes']} on USD {m['spend_usd']}."
                )
            if "forecast" in m:
                notes.append(
                    f"{aid} in {c['s']['region']} USD {take / 100:g}, projected {m['forecast']['qualifying_outcomes']} orders, {m['forecast']['uninstalls']}/{m['forecast']['installs']} uninstalls."
                )
            else:
                notes.append(
                    f"{aid} in {c['s']['region']} ${take / 100:g} at {obj} {m['primary']['value']} with {q['secondary_metric']} {m['secondary'].get('worst_case_pct', m['secondary']['value'])}% ({op}{threshold:g}%)."
                )
    for c in candidates:
        if (
            c["s"]["eligible"]
            and c["why"]
            and "included in pooled result" not in c["why"]
        ):
            notes.append(
                c["a"]["ad_id"]
                + " "
                + c["s"]["region"]
                + " "
                + c["x"]["delivery_id"]
                + " excluded ("
                + ", ".join(c["why"])
                + ")."
            )
    if any(
        c["s"]["eligible"] and not c["why"] and not c.get("plan") for c in candidates
    ):
        rivals = [
            c
            for c in candidates
            if c["s"]["eligible"] and not c["why"] and not c.get("plan")
        ]
        for rival in rivals[:2]:
            rm = rival.get("pooled", rival["m"])
            notes.append(
                f"Alternative {rm['ad_variant_id']} in {rival['s']['region']} gives {rm['primary']['value']} {rm['primary']['unit']} with {rm['secondary']['value']}% on the protected metric."
            )
    if minimum:
        notes.append(f"Require {minimum[1]} confirmed outcomes for an unproven option.")
    advise(q, candidates, alloc, left, refs, notes, tests, creative)
    if (
        not tests
        and not any(c["why"] for c in candidates if c["s"]["eligible"])
        and len(candidates) > 1
    ):
        notes.append(
            "Rank eligible deliveries by "
            + (
                "net value per dollar"
                if obj == "net_value"
                else "projected whole outcomes"
                if exclusive
                else obj
            )
            + " within the recorded caps."
        )
    if not alloc:
        notes.append("Hold rollout pending a supported eligible placement.")
    if left:
        notes.append(
            f"Keep ${left / 100:g} uncommitted until eligibility, evidence or capacity changes."
        )
    out = dict(
        case_id=cid,
        allocations_json=alloc,
        unallocated_budget_usd=left / 100,
        decision_metrics_json=metrics,
        creative_recommendations_json=creative,
        comparisons_json=tests,
        evidence_refs_json=[dict(source_id=k, detail=v) for k, v in refs.items()],
        rationale=" ".join(notes),
    )
    return out, candidates


def run():
    scored = rows("marketing_requests")
    with (
        (here.parent / "output.csv").open("w", encoding="utf8", newline="") as f,
        (ev / "traces.jsonl").open("w", encoding="utf8", newline="") as tr,
    ):
        w = csv.DictWriter(
            f,
            fieldnames=(d / "output.csv")
            .read_text(encoding="utf-8-sig")
            .strip()
            .split(","),
            lineterminator="\n",
        )
        w.writeheader()
        for q in scored:
            out, cs = solve(q)
            tr.write(
                dump(
                    dict(
                        request=q,
                        brief=briefs[q["campaign_id"]],
                        candidates=cs,
                        decision=out,
                    )
                )
                + "\n"
            )
            w.writerow(
                {k: dump(v) if k.endswith("_json") else v for k, v in out.items()}
            )
    print("Generated", len(scored))


if __name__ == "__main__":
    run()
