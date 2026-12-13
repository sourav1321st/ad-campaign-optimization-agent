# Campaign budget agent

Use Python 3.12 (tested on Windows with 3.12.10). Extract code.zip into a directory called code beside the unchanged dataset directory. All commands below start at their parent directory. A virtual environment is recommended. Install dependencies with `python -m pip install -r code/requirements.txt`.

## Reproduction

Run `python code/main.py` to generate output.csv and code/evaluation/traces.jsonl. Run `python code/evaluation/main.py` to regenerate the evaluation and usage reports. Each run replaces its generated files. The first command never reads sample labels. The evaluator loads them only to compare the agent's separately generated practice decisions. No passwords, prompts for a hosted model, service configuration or runtime model weights are required.

The callable Python API is `main.solve(request)` with code on the Python import path. Supply a dictionary from csv.DictReader on marketing_requests.csv. It returns the eight output fields as native objects and the evidence trace for the request. The batch writer serializes the arrays directly. Each trace line includes the request, brief, evidence, candidates, exclusions and decision. Candidate keys s, x, a, rr, y, z, l and m denote scope, delivery, ad, retrieved reports, selected outcome, selected secondary, current limit and metrics. plan and cap are in cents.

## How the decision works

* main.py opens the SQLite inputs read-only and retrieves delivery-specific evidence through the cutoff. It selects published, effective limits, matches the qualifying outcome definition, distinguishes pending from zero and checks guardrails before rounding. Earlier snapshots are never summed with revisions. The request controls signed pricing, projection rules and decision-specific limits.
* vision.py interprets placement terms against cached image and video annotations and the actual caption, CTA and segment bounds. assets.json identifies each original by path, SHA-256 and contact-sheet index. Codex reviewed all image thumbnails and sampled video frames during development, with targeted frame checks for placement details. These are observations about the supplied assets, not case labels. There is no runtime inference call. Audio was not transcribed. Optional command `python code/media.py` decodes the supplied files locally, rebuilding the manifest and jpg.jpg and mp4.jpg contact sheets. It does not regenerate the semantic annotations. Reinspect assets before changing annotations or reusing this code on different media.
* reasoning.py reconstructs comparisons from the recorded arms and assignment audit. It combines compatible treatment batches by adding counts and spend, and reports compromised or incomplete batches separately. Multiple creative differences constrain attribution to the bundle. Test proposals estimate cost and reporting delays separately from bookings.
* main.py uses SciPy HiGHS for continuous budget splits with nested market and ad caps in integer cents. It enumerates overlapping fixed plans and ranks indivisible offers by projected whole outcomes or contribution. Linear efficiency assumes observed yield over the approved spending range. Unclear or ineligible spending remains unallocated.
* advice.py interprets recurring request language, evaluates reference comparability, and builds the test, creative or booking explanation. The rules target the supplied business vocabulary. Novel wording or conflicting creative instructions may require additional review.

## Evaluation and limits

The evaluator reads the emitted CSV, original SQLite data and traces. It recalculates reported metrics and timing, checks eligibility, limits, citations and treatment coverage, and tests deliberately corrupted recommendations. Its optimization check uses traced eligibility and scores, so a shared interpretation error may escape it. It checks creative evidence and test structure programmatically. It cannot establish that every artistic interpretation or causal conclusion is correct. The evaluation report distinguishes sample field matches from official scoring.

The scored path uses no random sampling and has no API cost. Numerical solver versions can affect ties. Use the supplied versions and original media. The usage report identifies the final CSV by hash. Source data and installed packages are excluded from this archive.
