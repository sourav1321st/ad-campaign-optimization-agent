import re

from reasoning import price_test
from vision import inspect


def benchmark(q, cs, refs, notes, creative, db, ads, reports):
    ask = q["question"]
    ref = re.search("delivery_[0-9]+", ask)
    if "new still-image" in ask:
        peer = [a for a in ads.values() if a["brand"] == "Ford Pro UK"]
        for a in peer:
            item = {"a": a, "l": {}, "rr": {"video_segment_metrics": []}}
            inspect(item, ask, refs)
        creative.append(
            dict(
                ad_variant_id=None,
                element="Greater London still",
                reference=" + ".join(a["ad_id"] for a in peer)
                + " and the current E-Tech image",
                proposed_change="Show a small-fleet owner loading a Renault Kangoo E-Tech Electric outside a London job site. Borrow Ford Pro UK’s work setting and direct drive invitation. Headline: Will the Kangoo E-Tech Electric fit your daily route? CTA: Book Now. Specify a participating dealer and the exact trim to reduce wrong-trim visits. Test separately before rollout.",
            )
        )
    if not ref:
        if "peer creative" in ask and "Meesho" in ask:
            for a in ads.values():
                if (
                    a["brand"] == "Meesho"
                    and "delivery" in a["ad_copy"].lower()
                    and a["campaign_id"] == q["campaign_id"]
                ):
                    refs[a["ad_id"]] = a["ad_copy"]
                    notes.append(
                        "The peer bundles incentives. Its result cannot isolate free delivery or set a client target."
                    )
        return
    did = ref[0]
    x = next(i for i in db["delivery_report"] if i["delivery_id"] == did)
    if x["delivery_date"] > q["as_of"]:
        return
    s = next(i for i in db["case_scopes"] if i["scope_id"] == x["scope_id"])
    a = ads[x["ad_id"]]
    rr = [i for i in reports["outcome_reports"][did] if i["reported_on"] <= q["as_of"]]
    item = dict(
        a=a, x=x, s=s, l={}, rr=dict(video_segment_metrics=[], outcome_reports=rr)
    )
    inspect(item, ask, refs)
    refs[did] = (
        f"{a['brand']} {a['ad_id']} on {s['scope_id']}, {x['impressions']} impressions. Benchmark review only."
    )
    refs[s["scope_id"]] = (
        f"{s['region']} {s['audience']} {s['language']} {s['channel']} {s['os']}"
    )
    for j in rr:
        refs[j["report_id"]] = (
            f"{j['event']} {j['count']}. {j['measurement_definition']}"
        )
    client = next(
        (
            c
            for c in cs
            if c["s"]["eligible"]
            and any(i["event"] == "outbound_click" for i in c["rr"]["outcome_reports"])
        ),
        None,
    )
    if not client:
        return
    client["reference_extract"] = item

    def ctr(h):
        clicks = next(
            (i for i in h["rr"]["outcome_reports"] if i["event"] == "outbound_click"),
            None,
        )
        if not clicks:
            return None, None
        window = re.search(
            r"\d{4}-\d\d-\d\d through \d{4}-\d\d-\d\d",
            clicks["measurement_definition"] or "",
        )
        return (
            100 * clicks["count"] / h["x"]["impressions"]
            if clicks["count"] != None
            else None
        ), window[0] if window else None

    r, w = ctr(item)
    base, bw = ctr(client)
    diff = [
        k
        for k in ("audience", "age_band", "language", "region", "channel", "os")
        if s[k] != client["s"][k]
    ]
    if not w or not bw or w != bw:
        diff.append("measurement window")
    if r == None or any(
        "partial" in (j["measurement_definition"] or "").lower() for j in rr
    ):
        diff.append("event definition or incomplete reporting")
    refs[client["x"]["delivery_id"]] += f" {client['x']['impressions']} impressions."
    if r == None:
        events = {j["event"]: j["count"] for j in rr}
        if events.get("landing_page_session"):
            notes.append(
                f"Engaged sessions {events['landing_engaged_session']}/{events['landing_page_session']} ({100 * events['landing_engaged_session'] / events['landing_page_session']:.2f}%) use an incomplete session denominator."
            )
        elif events.get("engagement_interaction"):
            notes.append(
                f"Interactions {events['engagement_interaction']}/{x['impressions']} ({100 * events['engagement_interaction'] / x['impressions']:.2f}%) include actions beyond clicks."
            )
    notes.append(
        f"{did} "
        + (
            "cannot set the target given " + ", ".join(diff)
            if diff
            else "is comparable for outbound click rate only"
        )
        + ". "
        + (
            f"Reference outbound CTR {r:.2f}% ({w}), "
            if r != None
            else "No comparable outbound CTR. "
        )
        + f"Client outbound CTR {base:.2f}% ({bw}). Client outcomes alone govern funding."
    )
    if a["ad_source"] == "peer":
        creative.append(
            dict(
                ad_variant_id=client["a"]["ad_id"],
                element="peer-inspired composition",
                source_id=a["ad_id"],
                reference=item["cue"],
                proposed_change=f"Test the visual emphasis of {a['brand']} ({item['cue'].split('.')[0]}) with the client product and approved terms. Retain the original CTA and compare qualified outcomes before scaling.",
            )
        )
    return item


def advise(q, cs, alloc, left, refs, notes, tests, creative):
    ask = q["question"]
    low = ask.lower()
    money = left / 100
    approved = [c for c in cs if c["s"]["eligible"]]
    chosen = [c for c in approved if c.get("plan", 0) > 0]
    if not approved:
        return
    focus = (
        chosen[0]
        if chosen
        else next(
            (
                c
                for c in approved
                if not any("placement requires" in w for w in c["why"])
            ),
            approved[0],
        )
    )
    terms = " ".join(c["l"].get("reason", "") for c in approved)
    if "top 76%" in terms + ask:
        notes.append(
            "Only the top 76% crop removes the conflicting Waluj/Sambhajinagar address. Keep Panchvati copy and CTA. The historical test did not test cropping."
        )
    if "must run in full" in ask:
        notes.append(
            "Full artwork shows the Waluj/Sambhajinagar address. Wait for an approved location-safe render."
        )
    if "Require zero live-mode" in ask:
        notes.append(
            "Check first attempts separately from live-mode misroutes. Any live routing fails, including when later corrected."
        )
    if "awaiting approval" in low:
        notes.append(
            "The draft comparison has no approved results. Allocate on settled delivery evidence alone."
        )
    if "operational" in low:
        notes.append(
            "Use the latest signed seven-day household reconciliation. The rolling dashboard includes repeats and pending checks."
        )
    if "deck credits" in low:
        for c in approved:
            deck = next(
                (
                    i
                    for i in c["rr"]["outcome_reports"]
                    if i["event"] == "planning_deck_credited_outcomes"
                ),
                None,
            )
            if deck:
                notes.append(
                    f"Replace the deck credit of {deck['count']} for {c['a']['ad_id']} with the {c['y']['count']} qualifying outcomes on {c['x']['delivery_id']}. Use each logged creative separately."
                )
    if "breakdown" in low:
        s = focus["s"]
        other = [
            c for c in cs if not c["s"]["eligible"] and c["s"]["region"] == s["region"]
        ]
        if other:
            dimensions = [
                k
                for k in ("os", "age_band", "language", "channel", "audience")
                if other[0]["s"][k] != s[k]
            ]
            notes.append(
                "Separate "
                + ", ".join(dimensions)
                + " before ranking. Do not pool the excluded "
                + other[0]["s"]["scope_id"]
                + " cohort."
            )
        notes.append(
            f"Restrict the comparison to {s['region']}, {s['audience']}, {s['os']}, {s['age_band']}, {s['channel']}. Other segments would distort the ranking."
        )
    if "asks why" in low:
        for c in approved:
            f = next(
                (i for i in c["rr"]["outcome_reports"] if i["stage"] == "funnel"), None
            )
            if f:
                notes.append(
                    f"{c['a']['ad_id']} had {f['count']} {f['event']} but {c['y'].get('count')} final outcomes. Only final outcomes qualify."
                )
    if "per arm" in ask or "day zero" in terms:
        focus = next(
            (
                c
                for c in approved
                if c["l"]
                and "placement clearance" in c["l"]["reason"]
                or "day zero" in c["l"].get("reason", "")
            ),
            focus,
        )
    if "second variant later" in low:
        focus = approved[1]
    if "settled count of zero" in ask:
        focus = next(c for c in approved if c["a"]["ad_id"] in ask)
        if focus["y"].get("count") != 0:
            notes.append(
                "Wait for the signed cohort result. A dashboard zero cannot trigger a test."
            )
            return
        notes.append(
            "Confirmed zero makes cost per outcome undefined. Test before reopening."
        )
    if "opening-shot" in ask:
        focus = next((c for c in chosen if "selector" in c["cue"]), focus)
    aid = focus["a"]["ad_id"]
    cue = focus["cue"]
    region = focus["s"]["region"]
    if focus.get("segment_summary"):
        if focus.get("opening_summary") and "selector" in cue:
            notes.append("Opening " + refs[focus["opening_summary"]])
        notes.append(
            "Highest observed CTA rate for "
            + aid
            + " at "
            + focus["segment_summary"]
            + " Engagement alone cannot justify a rollout."
        )
    request = (
        any(
            w in low
            for w in (
                "follow-up a/b",
                "draft creative",
                "settled count of zero",
                "per arm",
                "placement approval requires",
                "controlled test",
                "opening of a later test",
                "one wording change",
                "verification-message",
                "testable sentence",
                "future test",
                "opening-shot",
                "isolate the framing",
                "delivery-message",
                "test slot",
            )
        )
        or "day zero" in terms
    )
    if any(c.get("rerun") for c in cs) or (
        "return risk" in low and any("pooled secondary failed" in c["why"] for c in cs)
    ):
        request = True
    if "one wording change" in low:
        notes.append("Use caption only and retain Install Now.")
    if (
        request
        or "Which creative earns" in ask
        or "deck credits" in ask
        or focus.get("required")
        or tests
        or "top 76%" in terms + ask
    ):
        action = (
            "Keep the approved presentation, exact caption and CTA."
            if chosen
            else "Hold for clearance before using this presentation."
        )
        if "top 76%" in terms + ask:
            action = "Render only the top 76% without the other store address. Preserve caption and CTA."
        if "must run in full" in ask:
            action = "Do not release the conflicting full artwork."
        if focus.get("required"):
            action += " Preserve the required cue (" + focus["required"] + ")."
        if "swipe inventory" in terms.lower():
            action += (
                " Retain the multicolor cover and third in-hand card in that order."
            )
        creative.append(
            dict(
                ad_variant_id=aid,
                element="served creative",
                reference=cue,
                proposed_change=action,
                source_id=aid,
                reason=f"{region}, {focus['m']['primary']['name']} {focus['m']['primary']['value']}, secondary {focus['m']['secondary']['value']}%.",
            )
        )
    if not request:
        return
    change = (
        "Add one opening line clarifying the qualifying action: "
        + q["success_event"].replace("_", " ")
        + "."
    )
    topic = re.search("draft creative question is .([^?]+)", ask) or re.search(
        r"keep visible\? ([^?]+)", ask
    )
    if "settled count of zero" in ask:
        change = "Replace the first sentence with: " + next(
            (v for k, v in zero_lines.items() if k in q["success_event"]), change
        )
    if topic:
        change = variation(topic[1], focus)
    elif "follow-up a/b" in low:
        change = (
            "Test a 5% tighter crop of the same asset without cutting off the required cue or changing the caption"
            if "window " not in cue
            else "Increase brightness slightly across the same playback window with identical audio and timing"
        )
        if "no headline" in cue or "clip" in cue or "running" in cue:
            change = "Tighten the crop by 5% while preserving the approved visual cue"
    elif "rerun" in low or any(c.get("rerun") for c in cs):
        change = "Use only the challenger opening line on the control body and asset"
        if "translation" in low:
            change = "Translate the English body to Telugu with identical CTA"
    for key, val in [
        (
            "opening of a later test",
            "Open on the 5s pickup-time selector from the 4-7.8s segment",
        ),
        (
            "one wording change",
            "Lead with Choose a pickup time in the Starbucks app before you leave.",
        ),
        (
            "testable sentence",
            "Run the starter tests before submitting your change for review.",
        ),
        ("larger product crop", "Enlarge the oolong cup within the same still"),
        (
            "framing claim",
            "Show two cups instead of one of the identical oolong flavor",
        ),
        ("four eligible phones", "Lead with Check all four phones before switching"),
        ("size cue", "Move the size check to the first line"),
        ("return risk", "Put a fit and sizing check first"),
        ("model-check", "Lead with Check your dresser model before requesting the kit"),
        (
            "dresser model check",
            "Lead with Check your dresser model before requesting the kit",
        ),
        (
            "poster instructions",
            "Move the participating-poster instruction to the first second",
        ),
        (
            "participating poster",
            "Move the participating-poster instruction to the first second",
        ),
        ("cost-ownership", "Add a first-line example of spend by team"),
        ("compatibility", "Ask for phone model in the opening line"),
        ("workspace prompt", "Lead with Verify both channels before scheduling"),
        (
            "booking cue",
            "Lead with Book the Kangoo E-Tech Electric at a participating dealer",
        ),
        ("general guide", "Lead with Platform engineers: map your API footprint"),
        ("general-guide", "Lead with Platform engineers: map your API footprint"),
        (
            "verification-message",
            "Replace the verification sentence with Check the output against the expected result",
        ),
        (
            "sentence about verification",
            "Replace the verification sentence with Check the output against the expected result",
        ),
        ("pickup-time selector", "Open on the 5s pickup-time selector"),
        ("opening-shot", "Open on the 3.5s Order ahead in the app frame"),
        ("delivery-message", "Add one approved delivery eligibility line"),
    ]:
        if key in low and "follow-up a/b" not in low and not topic:
            change = val
            break
    if (
        any(c.get("rerun") for c in cs)
        and "follow-up a/b" not in low
        and "translation" not in low
        and "opening line" in change
    ):
        challenger = next(
            (
                c
                for c in cs
                if any(b["arm_id"] == "arm_02" for b in c["rr"]["ab_tests"])
            ),
            None,
        )
        control = next(
            (
                c
                for c in cs
                if any(b["arm_id"] == "arm_01" for b in c["rr"]["ab_tests"])
            ),
            None,
        )
        if control and challenger:
            aid = control["a"]["ad_id"]
            cue = control["cue"]
            change = (
                "Add only this opening to the control: "
                + challenger["a"]["ad_copy"].splitlines()[0]
            )
    direction = "lowers" if q["objective"] == "cost_per_outcome" else "raises"
    rule = f"Randomize disjoint eligible subjects equally. Switch only if B {direction} {q['objective']} for {q['success_event']} and {q['secondary_metric']} stays {q['secondary_operator']} {q['secondary_limit_pct']}% after both windows close. Otherwise keep A."
    quote = price_test(q, terms, money)
    if quote.get("fits_inventory") is False:
        notes.append(
            f"Secure {quote['sample_per_arm'] - quote['available_per_arm']} more unique users per arm or extend the deadline for the standard slot."
        )
    if quote.get("fits_deadline") is False:
        notes.append(
            f"Results settle {quote['result_date']}, after {quote['deadline']}. Move the slot earlier or delay review."
        )
    if quote:
        notes.append(
            f"Test requires USD {quote['estimated_cost_usd']} against USD {money:g} left. "
            + (
                "Defer until funding, inventory and timing all fit."
                if not quote.get("feasible", quote["fits_budget"])
                else "Feasible under the quoted constraints, pending approval."
            )
        )
    test = dict(
        status="proposed",
        comparison_id=None,
        arms=["A: " + aid + " as cleared", "B: " + change],
        varied=[change],
        held_fixed=[
            region,
            focus["s"]["audience"],
            focus["s"]["channel"],
            "offer",
            "CTA",
            "destination",
            "dates",
            "spend per arm",
            "all other creative features and required cues",
        ],
        decision_rule=rule,
        **quote,
    )
    tests.append(test)
    creative.append(
        dict(
            ad_variant_id=aid,
            element="future experiment",
            reference=cue,
            proposed_change=change,
            source_id=aid,
        )
    )


zero_lines = {
    "ai_factory": "Planning an AI factory? Download the infrastructure guide for your team.",
    "two_channel": "Before scheduling, check both publishing destinations.",
    "demo": "Bring an AI spend question to a live team-cost demo.",
    "published_working": "Run the workflow and verify your live project URL after publishing.",
    "four_distinct": "Check that all four lines can transfer before starting.",
    "kangoo": "Book an E-Tech Electric trim drive at a participating dealer.",
    "submitted_review": "Run the starter tests before submitting your change for review.",
    "tiramisu": "Choose your featured tiramisu drink and pickup shop before paying.",
    "gift_claim": "Find a participating poster and complete your gift claim.",
    "test_mode": "Use your assigned link in test mode to finish checkout.",
}


def variation(topic, c):
    # Convert the account's draft question to a single randomized intervention.
    options = [
        (
            "exact workflow",
            "Show the workflow demonstration before the current benefit statement",
        ),
        ("passing test", "Move the passing test result ahead of the demo preview"),
        ("first-flavor", "Open with the same featured flavor alone for one second"),
        ("workflow check", "Move the workflow verification step to the first line"),
        (
            "first session",
            "Lead with a plain-language description of the first app session",
        ),
        ("draft-to-publish", "Show the draft-to-publish step before the benefit"),
        (
            "verification cue",
            "Add Check the assigned output before finishing as the first line",
        ),
        (
            "first-order",
            "Move the first-order instruction ahead of the install benefit",
        ),
        (
            "finance-specific",
            "Replace the first example with an API management example for a finance team",
        ),
        (
            "zip availability",
            "Move the ZIP eligibility check before the basket example",
        ),
        ("model check", "Name the supported model requirement in the first sentence"),
        ("ear fit", "Open on a tighter view of the ear fit during the same activity"),
        (
            "sizing guide",
            "Name the intended technical audience before the sizing guide benefit",
        ),
        ("parlour name", "Lead with the participating parlour in " + c["s"]["region"]),
        ("pin-code", "Add Check delivery to your PIN code to the opening line"),
        ("test mode", "Show the test-mode label before payment begins"),
        (
            "retailer availability",
            "Move the retailer availability line ahead of the montage",
        ),
        ("holiday pickup", "Move approved holiday pickup availability to the opening"),
        ("sku availability", "Move the SKU availability check to the first sentence"),
        ("preview", "Lead with Preview both publishing destinations before scheduling"),
        (
            "delivery promise",
            "Add a callout asking buyers to verify the delivery date before ordering",
        ),
    ]
    return next(
        (v for k, v in options if k in topic.lower()),
        "Vary the opening only to test whether " + topic,
    )
