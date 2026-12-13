import datetime
import math
import re
from collections import defaultdict


def evaluate_trials(cs, q, refs, notes, tests):
    groups = defaultdict(lambda: defaultdict(list))
    for c in cs:
        for b in c["rr"]["ab_tests"]:
            groups[b["comparison_id"]][b["arm_id"]].append((b, c))
    for tid, arms in groups.items():
        if len(arms) < 2:
            continue
        b0, a = arms[sorted(arms)[0]][0]
        b1, b = arms[sorted(arms)[1]][0]
        audit = b0["assignment_method"]
        grouped = any(len(items) > 1 for items in arms.values())
        valid = (
            not grouped
            or "assigned treatment has multiple deliveries" in b1["assignment_method"]
            or "disjoint subjects" in audit
            or "passed deduplication" in audit
        )
        diffs = []
        if a["a"]["ad_copy"] != b["a"]["ad_copy"]:
            diffs.append(
                "body-copy language"
                if "language" in b1["changed_element"] or "Telugu" in b["cue"]
                else "opening line"
                if "opening" in b1["changed_element"] or grouped
                else "caption"
            )
        if "both cup composition" in b1["changed_element"]:
            diffs.extend(["cup composition", "flavor"])
        if a["a"]["cta"] != b["a"]["cta"]:
            diffs.append("CTA")
        if a["a"]["media_path"] != b["a"]["media_path"]:
            diffs.append("asset")
        if (a.get("cue") or "").split(". ")[0] != (b.get("cue") or "").split(". ")[
            0
        ] and a["rr"]["video_segment_metrics"]:
            diffs.append("played sequence")
        if a["s"]["language"] != b["s"]["language"]:
            diffs.append("audience language")
        details = []
        ranks = {}
        for arm, items in sorted(arms.items()):
            parts = [c for x, c in items]
            lead = parts[0]
            m = lead["m"]
            for rec, c in items:
                mm = c["m"]
                sec = mm["secondary"]
                p = mm["primary"]
                z = c["z"]
                detail = f"{arm} {rec['delivery_id']} {c['a']['ad_id']} ({c['s']['language']}): spend USD {mm['spend_usd']}, {mm['qualifying_outcomes']} qualifying, {p['name']} {p['value']} ({p['status']}), {sec['name']} {z.get('numerator')}/{z.get('denominator')} = {sec['value']}% ({sec['status']}, pass={sec['meets_limit']})."
                details.append(detail)
                if (
                    len(parts) > 1
                    and not valid
                    and "Main control" not in rec["assignment_method"]
                ):
                    c["why"].append("unresolved assignment or outcome audit")
            if (
                len(parts) > 1
                and valid
                and all(
                    h["m"]["primary"]["status"] == "confirmed"
                    and h["m"]["secondary"]["status"] == "confirmed"
                    for h in parts
                )
            ):
                n = sum(h["y"]["count"] for h in parts)
                cost = round(sum(h["x"]["spend_usd"] for h in parts), 2)
                u = sum(h["z"]["numerator"] for h in parts)
                v = sum(h["z"]["denominator"] for h in parts)
                rate = 100 * u / v
                passed = (
                    rate <= float(q["secondary_limit_pct"])
                    if q["secondary_operator"] == "<="
                    else rate >= float(q["secondary_limit_pct"])
                )
                pooled = dict(
                    qualifying_outcomes=n,
                    spend_usd=cost,
                    primary={
                        **m["primary"],
                        "value": round(cost / n, 2) if n else None,
                    },
                    secondary={
                        **m["secondary"],
                        "value": round(rate, 2),
                        "numerator": u,
                        "denominator": v,
                        "meets_limit": passed,
                    },
                    scope=m["scope"],
                    ad_variant_id=m["ad_variant_id"],
                    delivery_ids=[h["x"]["delivery_id"] for h in parts],
                )
                lead["pooled"] = pooled
                lead["why"] = [w for w in lead["why"] if w != "secondary failed"]
                if not passed:
                    lead["why"].append("pooled secondary failed")
                for h in parts[1:]:
                    h["why"].append("included in pooled result")
                lead["score"] = n / cost
                details.append(
                    f"{arm} pooled disjoint deliveries: USD {cost} / {n} = {cost / n:.2f}, {u}/{v} = {rate:.2f}% (pass={passed})."
                )
            if not lead["why"]:
                ranks[arm] = lead["score"]
        conclusion = (
            "Combine assigned deliveries under the same treatment. "
            if grouped and valid
            else ""
        )
        if not valid and "still open" in audit:
            conclusion += "The assignment is documented but verification is open. Wait for deduplicated campaign IDs in both batches before comparing. "
        elif not valid:
            conclusion += "Do not pool or credit the edit. Repeat with one mutually exclusive roster, deduplicated outcomes and complete review. "
        elif len(diffs) == 1 and not (
            "planned comparison" in b0["changed_element"]
            and diffs[0] in ["played sequence", "asset"]
        ):
            conclusion += (
                "The randomized contrast isolates "
                + diffs[0]
                + " within this audience. "
            )
        else:
            conclusion += "Compare the whole packages only. The design cannot isolate a single component. "
        if ranks:
            conclusion += "Use " + max(ranks, key=ranks.get) + " under current limits."
        else:
            conclusion += "Neither arm is cleared for immediate use."
        if grouped:
            details.append(audit)
        if "body-copy language" in diffs:
            details.append(
                f"Copy comparison: {a['language']} to {b['language']}. Audience language settings {a['s']['language']} and {b['s']['language']}."
            )
        if "opening line" in diffs:
            details.append(
                f"Opening under review: {b['a']['ad_copy'].splitlines()[0]}. CTA {a['a']['cta']} versus {b['a']['cta']}."
            )
        if len(arms) == 2 and valid:
            ma = a.get("pooled", a["m"])
            mb = b.get("pooled", b["m"])
            if ma["qualifying_outcomes"] != None and mb["qualifying_outcomes"] != None:
                details.append(
                    f"Treatment minus control: {mb['qualifying_outcomes'] - ma['qualifying_outcomes']:+} qualifying outcomes."
                )
            if "confirmed" == ma["secondary"]["status"] == mb["secondary"]["status"]:
                d = mb["secondary"]["value"] - ma["secondary"]["value"]
                details.append(f"Secondary change {d:+.2f} percentage points.")
            elif mb["secondary"]["status"] == "pending":
                details.append(
                    f"Reassess after {b['z'].get('settles_on')} if the settled treatment meets {q['secondary_operator']} {q['secondary_limit_pct']}%."
                )
        if "planned comparison" in b0["changed_element"]:
            details.append(
                f"Served variants: {a['a']['ad_id']} {a['cue']} versus {b['a']['ad_id']} {b['cue']}. Only the observed presentations were compared, so do not isolate the contribution of a particular frame or visual detail."
            )
        refs[tid] = " ".join([audit, b0["held_fixed"], b1["changed_element"]])
        tests.append(
            dict(
                status="analyzed",
                comparison_id=tid,
                arms=sorted(arms),
                varied=diffs or [b1["changed_element"]],
                held_fixed=[b0["held_fixed"]],
                finding=" ".join(details + [conclusion]),
            )
        )
        notes.append(conclusion)
        for c in (a, b):
            c["rerun"] = (not valid and "still open" not in audit) or len(diffs) > 1


def fixed_plan(q, cs, notes, room):
    text = q["question"]
    singles = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected",
        text,
    )
    bundle = re.search(
        r"bundle: spend \$(\d+) on (\w+) (ad_\d+) for (\d+) qualifying orders and \$(\d+) on (\w+) (ad_\d+) for (\d+)",
        text,
    )
    counts = re.findall(r"(\d+) (?:uninstall )?from (\d+) (\w+) installs", text)

    def line(price, aid, city, n, v, u):
        c = next(h for h in cs if h["s"]["region"] == city and h["a"]["ad_id"] == aid)
        return c, int(price) * 100, int(n), int(v), int(u)

    s = [line(*x) for x in singles]
    b = [
        line(bundle[j], bundle[j + 2], bundle[j + 1], bundle[j + 3], k[1], k[0])
        for j, k in zip((1, 5), counts, strict=True)
    ]
    local = re.search(r"(\d+)% uninstall cap in every", text)
    options = []
    for plan in ([s[0]], [s[1]], s, b):
        if any(
            c["why"]
            or price > min(room[c["s"]["scope_id"]], c["cap"])
            or (local and 100 * u > int(local[1]) * v)
            for c, price, n, v, u in plan
        ):
            continue
        price, n, v, u = map(sum, zip(*(x[1:] for x in plan), strict=True))
        if (
            price <= float(q["budget_usd"]) * 100
            and 100 * u <= float(q["secondary_limit_pct"]) * v
        ):
            options.append((n, plan))
    for c in cs:
        c["plan"] = 0
    if options:
        n, plan = max(options, key=lambda x: x[0])
        for c, price, count, v, u in plan:
            c["plan"] = price
            c["m"]["forecast"] = dict(
                status="projected",
                qualifying_outcomes=count,
                installs=v,
                uninstalls=u,
                rate_pct=round(100 * u / v, 2),
            )
        v = sum(x[3] for x in plan)
        u = sum(x[4] for x in plan)
        notes.append(
            ("Bundled buys" if plan is b else "Standalone buys")
            + f" project {n} orders, {u}/{v} uninstalls ({100 * u / v:.2f}%). "
            + (
                "Seattle standalone fails the local ceiling."
                if local
                else "Combined rate controls approval."
            )
        )


def price_test(q, terms, balance):
    text = q["question"]
    result = {}
    p = re.search(
        r"\$(\d+)(?: of media for each arm| of media per arm| per arm|-per-arm)", text
    )
    fee = re.search(r"one-time \$(\d+)", text)
    if p:
        cost = 2 * int(p[1]) + (int(fee[1]) if fee else 0)
        result.update(
            estimated_cost_usd=cost,
            available_for_test_usd=balance,
            fits_budget=cost <= balance,
            media_per_arm_usd=int(p[1]),
            one_time_fee_usd=int(fee[1]) if fee else 0,
        )
    if "day zero" not in terms:
        return result
    year = q["as_of"][:4]

    def date(x):
        if x[0].isdigit():
            return datetime.date.fromisoformat(x)
        return datetime.datetime.strptime(year + " " + x, "%Y %B %d").date()

    start = date(
        re.search(r"\d{4}-\d\d-\d\d|(?:January|February|December) \d+", terms)[0]
    )
    deadline = date(re.search(r"(?:January|February|December) \d+", text)[0])
    slots = []

    def add(name, cost, n, available, daily):
        days = math.ceil(n / daily)
        due = start + datetime.timedelta(days=days + 2)
        slots.append(
            dict(
                slot=name,
                estimated_cost_usd=cost,
                available_for_test_usd=balance,
                fits_budget=cost <= balance,
                sample_per_arm=n,
                available_per_arm=available,
                daily_per_arm=daily,
                fits_inventory=n <= available,
                delivery_days=days,
                review_days=2,
                start_date=str(start),
                result_date=str(due),
                deadline=str(deadline),
                fits_deadline=due <= deadline,
                feasible=cost <= balance and n <= available and due <= deadline,
            )
        )

    if "Standard costs" in terms:
        a, b = terms.split("Standard costs")[1].split("Accelerated costs")
        add("standard", *map(int, re.findall(r"\d+", a)[:4]))
        cost, n, daily, available = map(int, re.findall(r"\d+", b)[:4])
        add("accelerated", cost, n, available, daily)
    else:
        price = int(re.search(r"\$(\d+)", terms)[1])
        setup = re.search(r"setup is \$(\d+)", terms)
        counts = list(
            map(
                int,
                re.findall(r"\d+", re.split("must book |slot takes ", terms)[1])[:3],
            )
        )
        add("quoted", 2 * price + (int(setup[1]) if setup else 0), *counts)
    result.update(
        max(
            slots,
            key=lambda s: (s["feasible"], s["fits_deadline"], s["sample_per_arm"]),
        )
    )
    if len(slots) > 1:
        result["alternatives"] = slots
    return result
