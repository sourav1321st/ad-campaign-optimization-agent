"""Visual annotations from frame and contact-sheet inspection, indexed by file hash manifest."""

import json
import re
from pathlib import Path

assets = json.loads(Path(__file__).with_name("assets.json").read_text())
pictures = """Amul storefront on blue with an address for Waluj Mahanagar, Sambhajinagar at the bottom
red and white Amul storefront beneath All of Amul, all in one place
crystal earbud close-up
man holding a disc-shaped item
dark device hero, black front and back
light silver device front and back
four hands with phones on blue, $25
black watch on a yellow shape
two people wearing open-ear earbuds
single served cocoa-topped cup with an ingredient inset
two matcha cups together with green layers
layered drink in a tall glass
single cup and inset
two matcha cups
layered drink
fan of several case colors
blue phone and case
hand holding a dark-red case with camera cutout
camera lens close-up
button diagram
person carrying a dark case
cases and accessories
phones on a red table
Battle Royale title on black
football season NFL shield and a lineup example
person eating with a drink
black T-shirt
red disc
van by a building under Clock in, fully charged
vehicle above a test drive invitation
group of drinks
glowing wearable
written anchoring headline above a person in red and a child
dresser tilt with headline
dresser tilt with headline
tilted dresser and open drawers beside a person, no headline
red chocolate gift display
reclining figure with Cut the bullspend
woman at table with Cut the bullspend
red and white outfit
purple and gold balloons
shoe boxes beneath a discount
white shoe with light upper and outlined Swoosh
all-black shoe
person opening a server cabinet
row of server racks
API sprawl artwork with Financial Services on the PDF cover
API sprawl artwork with general engineering PDF cover
two people by shelving
person holding a phone
AI costs. Clearer ownership. Team, project or key breakdown
AI spend changed. Know why. Provider and model breakdown
white van on grey with generic Renault Kangoo Van title
white van outdoors with E-Tech Electric title
Easy to set up. Ready to sell.
Switch to Square headline
white stem earbuds
over-ear AirPods Max 2
multi-product gift grid
Apple Watch close-up""".splitlines()
videos = """shared meal table with adults and children
solo man at kitchen counter beside chopped vegetables
blue AT&T card
Calico Critters figures on red
child with cottage playset
blue Coastal Collection headphones
purple postal booth
live Postal Service booth and presenter with purple board
purple graphic with gift promise and Secret Santa search line
presenter at open laptop
green-sweater discussion with laptop out of frame
phone case on white
automation screen
software interface
train rider in yellow holding a bar
isolated Salted Caramel Creme wrapper in hand
airport concourse
outdoor running
group-chat problem
presenter speaking to camera
animated figures and reindeer
animated figures and reindeer
Samsung cast introduction
Samsung presents cast introduction
Order in the app text
order-ahead app spot
purple Stripe animation
checkout tutorial presenter""".splitlines()
# Original time in seconds, observed frame description
frames = {
    7: [
        (0.25, "live postal booth with Postal Service sign"),
        (2, "presenter with purple Send a free gift secretly board"),
    ],
    8: [
        (
            0.25,
            "purple graphic: Send a free gift secretly to someone special. Search Cadbury Secret Santa",
        )
    ],
    0: [(7.5, videos[0])],
    1: [(7.5, videos[1])],
    2: [(2.5, "Same phones. New plan."), (9, "$25 per month per line for 4 lines")],
    12: [
        (4, "automation setup dialog with trigger fields"),
        (10.75, "generated draft notes with Highlights"),
    ],
    14: [(0.6, videos[14])],
    15: [(0.5, videos[15])],
    17: [
        (1, "forward-facing outdoor running and training caption"),
        (34, "side-on runner with blue open-ear clip"),
    ],
    18: [(1, "group-chat problem"), (9, "populated weekly shift schedule")],
    23: [(0.25, videos[23]), (10, "Quick Share screen on unfolded phone")],
    25: [(3.5, "Order ahead in the app"), (5, "pickup-time selector showing 3-6 mins")],
    26: [(22, "purple payment links title card")],
    27: [(23, "example checkout with payment-method list")],
}
# Match commercial requirements to observed properties, never to case identifiers.
rules = """training-story|forward-facing
fit placement|side-on
white sku display|white shoe
black sku placement|all-black
commuter-story|train rider
flavor-first|salted caramel
dark device hero|dark device
light silver device|light silver
awareness slot|group-chat
workflow-results|weekly shift
rate-card renewal|same phones
price-led|per line for 4
cast-led|samsung presents
how-it-works|quick share
general engineering pdf|general engineering
only the financial-services|financial services
dialogue teaser|green-sweater
work-session|open laptop
maximum 4-second|order ahead
working pickup-time|pickup-time selector
onboarding slot|automation setup
output-verification|highlights
model-check education|written anchoring
demonstration inventory|tilted dresser
test-flow explainer|payment-method
reminder placement|purple payment
only the english body|english body
telugu body copy|telugu body
meal-planning|shared meal
pantry-restock|solo man
cost ownership|team, project
provider-monitoring|provider and model
da hong pao with cap|single served
both matcha|two matcha
consideration page|generic renault
direct-booking|e-tech electric title
exactly one image|dark-red
swipe inventory|several case colors
silent graphic|purple graphic
live postal booth|live postal
caption-only placement|text only
football-season|football season
views-without-conversions|3m+
apple watch close-up|apple watch
first app order browsing|browse
weekend retailer|weekend
early-access drop|early-access
battle royale first|battle royale
cost and capacity|sizing
ai factory build|ai factory
quietcomfort coastal|quietcomfort
scheduled-post preview|scheduled post preview
country home play|country home
cozy cottage|cozy cottage
parbhani participating|parbhani
airpods max 2|airpods max
sandbox publish|sandbox
festive get-together|getting together
panchvati, nashik|panchvati
calendar-first|on the calendar
open-ear earbuds still|open-ear""".splitlines()


def inspect(c, q, refs):
    a = c["a"]
    paths = (a["media_path"] or "").splitlines()
    seg = c["rr"]["video_segment_metrics"]
    cue = []
    stats = []
    for j in seg:
        u = j["playbacks_at_start"]
        if not u:
            continue
        rate = 100 * j["cta_clicks"] / u
        detail = f"{j['segment_start_ms'] / 1000:g}-{j['segment_end_ms'] / 1000:g}s: {j['cta_clicks']}/{u} CTA clicks ({rate:.2f} per 100 starts), {j['playbacks_at_end']} at end."
        refs[j["segment_report_id"]] = detail
        stats.append((rate, detail))
    for p in paths:
        x = assets[p]
        i = x["index"]
        if p.endswith(".jpg"):
            cue.append(pictures[i])
            continue
        lo = min((j["segment_start_ms"] / 1000 for j in seg), default=0)
        hi = max((j["segment_end_ms"] / 1000 for j in seg), default=x["duration"])
        points = frames.get(i, [(0.25, videos[i])])
        cue.append(
            f"window {lo:g}-{hi:g}s: "
            + ", ".join(f"{t:g}s {v}" for t, v in points if lo <= t < hi)
        )
    copy = a["ad_copy"] or ""
    lang = (
        "Marathi body"
        if re.search("[\u0900-\u097f]", copy)
        else "Spanish body"
        if copy.startswith("Prueba ")
        else "Telugu body"
        if re.search("[\u0c00-\u0c7f]", copy)
        else ("English body" if copy.isascii() or "New to Flipkart" in copy else "copy")
    )
    c["language"] = lang.removesuffix(" body")
    c["cue"] = (
        "; ".join(cue) or "text only"
    ) + f". {lang}: {copy[:150]} | CTA {a['cta']}"
    if stats:
        c["segment_summary"] = max(stats)[1]
        c["opening_summary"] = min(seg, key=lambda j: j["segment_start_ms"])[
            "segment_report_id"
        ]
    refs[a["ad_id"]] = c["cue"] + " " + ", ".join(paths)
    terms = c["l"].get("reason", "").lower()
    if "Placement approval requires" in q:
        terms = (
            q.split("requires the shipped creative to use ")[-1].split(".")[0].lower()
        )
    for rule in rules:
        condition, need = rule.split("|")
        if condition in terms:
            c["required"] = need
            valid = need in c["cue"].lower()
            if condition == "exactly one image":
                valid &= len(paths) == 1
            if condition == "maximum 4-second":
                valid &= hi - lo <= 4
            if condition == "calendar-first":
                valid &= "checklist" not in copy.lower()
            if condition == "cost ownership":
                valid &= a["cta"] == "Learn More"
            if condition == "provider-monitoring":
                valid &= a["cta"] == "Request a demo"
            if not valid:
                c["why"].append("placement requires " + need)
            break
