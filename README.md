# site-measure
Daily public-page measurement of the SyncedOffice sites (SO-D553). Public URLs only; no secrets.

## What runs

`.github/workflows/measure.yml`, daily at 06:17Z, by hand, and on every pull request into main.
For each page in `sites.json` (Lane W's list):

| Measure | How it is read |
| --- | --- |
| Page status | one GET per page with the named agent `site-measure/1` (the sites refuse Python's default agent with 403, measured 6 Dec); anything but a 2xx answer, and no answer, is RED |
| Gate v1.2 | `gate/gate/frontend_gate.cjs` at three widths; the home page as marketing, other pages as article. `gate/` is so-frontend-gate v1.2 from website PR 16, published here under the MIT licence (`gate/LICENSE`, chat order fix-1204); its files are checked against `gate/SHA256SUMS.txt` and its own self-test runs before every measurement |
| Accessibility | axe-core inside the gate: serious and critical counts |
| Lighthouse | Lighthouse 13.6.0, mobile default profile, 3 runs: median and spread (max minus min) of the four categories; LCP, CLS and TBT medians |
| Bundle size | bytes of script, stylesheet, image and font transferred on first load, from the same runs |
| Visual difference | not measured until Lane W accepts a first baseline by pull request |
| Site lead time | not measured until each site serves a public build stamp |

Rules: a page that cannot be read is RED with its reason, never absent and never 0, and the run is red. The measurer's own self-test and its mutation run (`scripts/measure_selftest.py`)
run before every measurement.
A Lighthouse spread over 10 points marks the reading noisy, and its bars are not judged. The bars are
shadow for their first two weeks (SO-D398): recorded, not enforced.

## Where results go

`results/<date>.json` on the `results` branch, never on main. Only the `publish` job has contents write,
it never runs for a pull request, and it pushes only `refs/heads/results`. Main's ruleset (pull requests
only, no bypass actors) refuses any direct push, the job token's included.

The `results` branch has its own ruleset (5 Dec, chat order fix-1204): no deletion and no force push, no
bypass. It does not restrict ordinary updates, because GitHub refused the measure job's identity as a bypass
actor, and an update rule without one would also refuse the job. So an org member with write access can still
add a commit there.

## Checks

    python3 scripts/measure_selftest.py            # the cases
    python3 scripts/measure_selftest.py --mutate   # each guard neutered in a scratch copy; each must turn a case red
