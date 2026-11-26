"""
AnnaSaathi - AgriTrust Score v2  ("one counterparty = one vote")

ONE module used by BOTH the Flask app and trust_simulation.py, so the score you demo is the score you evaluate.

Idea (plain words)
  * Every deal with a person counts, at full value-weight, inside THAT person's vote about you.
  * But each person is only ONE voice: dealing with you 50 times does not give them 50 votes.
  * A vote counts more when the voucher is an established trader themselves (has dealt with other people),
    and less when the account exists only to vouch for you (isolated account).
  * A neutral prior (worth 4 voters) keeps new users at "no opinion yet", not "bad".

Formulas
  scored deal   : agreed value >= FLOOR and status Confirmed or Expired
  weight        : w = log10(value + 1)
  voucher j     : S_j = sum of w over Confirmed deals with j
                  F_j = sum of w over Expired deals with j that are charged to THIS user (did not confirm)
                  vote v_j = S_j / (S_j + F_j)
  credibility   : o_j = number of OTHER counterparties (not this user) j has completed scored deals with
                  a_j = max(A_MIN, min(1, o_j / K0))
  reliability   : C = (sum a_j*v_j + 0.5*PRIOR_VOTERS) / (sum a_j + PRIOR_VOTERS)
  responsiveness: R = answered within 24h / received   (if none received, e.g. a buyer: R = R_NEUTRAL, so every role is on one scale)
  score         : 70*C + 30*R - D, clamped to 0..100
                  D = 10 per Admin-resolved-against dispute, max 30
  shown         : numeric score only after >= 3 completed scored deals; before that "New User" label
  Admin flags   : isolated vouchers (>= 3 isolated AND >= 20% of vouchers)  - review trigger only, never a penalty
                  voucher cluster   (>= 3 vouchers whose OTHER partners are mostly this user's own vouchers) - review trigger only

Deal dict expected by this module (build it from your SQLite rows):
  {'farmer_id': int, 'buyer_id': int, 'value': float, 'status': 'Confirmed'|'Expired'|..., 'blamed': [user ids]}
  'blamed' = who did not confirm within 7 days (only used for Expired deals).

Run self-tests:  python3 trust_score.py
"""
import math
from collections import defaultdict

# ---- parameters (prototype choices; tune later on real data) ----
FLOOR = 1000.0          # deals below this are allowed but never scored
PRIOR_VOTERS = 4.0      # neutral prior, worth this many voters (prior mean 0.5)
K0 = 3.0                # other partners a voucher needs for full weight
A_MIN = 0.2             # minimum weight of an isolated voucher
W_C, W_R = 70.0, 30.0
R_NEUTRAL = 0.5         # responsiveness assumed when nobody wrote to this user (e.g. a buyer): neutral, not zero and not left out
D_PER_DISPUTE, D_CAP = 10.0, 30.0
MIN_COMPLETED = 3       # completed scored deals needed before a number is shown
ISO_ABS, ISO_SHARE = 3, 0.2   # Admin flag: at least 3 isolated vouchers AND >= 20% of all vouchers
ESTABLISHED_BACKERS = 5       # label "Established" at 5+ people backing you
CL_RATIO, CL_MIN = 0.6, 3     # cluster flag: voucher is "tight" if >= 60% of its other partners are also this user's vouchers; flag at >= 3 tight vouchers
PRICE_LOW, PRICE_HIGH = 0.4, 2.5   # deal price outside [0.4x, 2.5x] of mandi modal price -> Admin flag only


def _w(value):
    return math.log10(value + 1.0)


def is_scored(d):
    return d["value"] >= FLOOR and d["status"] in ("Confirmed", "Expired")


def build_index(deals):
    """Pre-compute per-user deal lists and each account's set of completed partners. Rebuild when deals change."""
    by_user, comp = defaultdict(list), defaultdict(set)
    for d in deals:
        if not is_scored(d):
            continue
        a, b = d["farmer_id"], d["buyer_id"]
        by_user[a].append(d)
        by_user[b].append(d)
        if d["status"] == "Confirmed":
            comp[a].add(b)
            comp[b].add(a)
    return {"by_user": by_user, "comp": comp}


def compute_trust_score(user_id, idx, answered_24h=0, received=0, disputes_lost=0):
    """Returns a dict. If shown is False there is no number yet (show the "New User" label)."""
    S, F = defaultdict(float), defaultdict(float)
    n_completed = 0
    for d in idx["by_user"].get(user_id, []):
        other = d["buyer_id"] if d["farmer_id"] == user_id else d["farmer_id"]
        if d["status"] == "Confirmed":
            S[other] += _w(d["value"])
            n_completed += 1
        elif user_id in d.get("blamed", ()):
            F[other] += _w(d["value"])
    if n_completed < MIN_COMPLETED:
        return {"shown": False, "score": None, "n_completed": n_completed, "C": None, "R": None, "R_used": None, "D": None,
                "backed_by": 0, "vouchers": [], "isolated": 0, "flag_isolated": False, "tight": 0, "flag_cluster": False,
                "label": "New User"}
    vouchers, num, den, isolated = [], 0.0, 0.0, 0
    for o in set(S) | set(F):
        tot = S[o] + F[o]
        if tot <= 0:
            continue
        vote = S[o] / tot
        other_partners = len(idx["comp"].get(o, set()) - {user_id})
        a = max(A_MIN, min(1.0, other_partners / K0))
        num += a * vote
        den += a
        isolated += 1 if other_partners == 0 else 0
        vouchers.append({"id": o, "vote": round(vote, 4), "weight": round(a, 4), "S": round(S[o], 4), "F": round(F[o], 4)})
    C = (num + 0.5 * PRIOR_VOTERS) / (den + PRIOR_VOTERS)
    D = min(D_CAP, D_PER_DISPUTE * disputes_lost)
    if received and received > 0:
        R = answered_24h / received
        R_used = R
    else:
        R, R_used = None, R_NEUTRAL      # nobody wrote to this user (e.g. a buyer): neutral, so all roles share one scale
    raw = W_C * C + W_R * R_used - D
    backed_by = sum(1 for v in vouchers if v["S"] > 0)
    backers = {v["id"] for v in vouchers if v["S"] > 0}
    tight = 0
    for o in backers:
        partners = idx["comp"].get(o, set()) - {user_id}
        if len(partners) >= 2 and len(partners & backers) / len(partners) >= CL_RATIO:
            tight += 1
    return {"shown": True, "score": max(0.0, min(100.0, raw)), "n_completed": n_completed, "C": C, "R": R, "R_used": R_used, "D": D,
            "backed_by": backed_by, "vouchers": sorted(vouchers, key=lambda v: -v["weight"]), "isolated": isolated,
            "flag_isolated": isolated >= ISO_ABS and isolated / len(vouchers) >= ISO_SHARE,
            "tight": tight, "flag_cluster": tight >= CL_MIN,
            "label": "Established" if backed_by >= ESTABLISHED_BACKERS else "Building"}


def price_outlier(unit_price, mandi_modal):
    """True if the agreed price per quintal is far from the local mandi modal price (Admin review flag only; no score effect)."""
    if not mandi_modal or mandi_modal <= 0 or unit_price is None:
        return False
    ratio = unit_price / mandi_modal
    return ratio < PRICE_LOW or ratio > PRICE_HIGH


# ----------------------------------------------------------------------------------------------------------------
def _deal(f, b, value, status="Confirmed", blamed=()):
    return {"farmer_id": f, "buyer_id": b, "value": value, "status": status, "blamed": list(blamed)}


def _self_test():
    # ---- worked example (must give 62.9) ----
    F_, B1, B2, B3 = 1, 101, 102, 103
    deals = [_deal(F_, B1, 20000), _deal(F_, B2, 8000), _deal(F_, B1, 5000), _deal(F_, B3, 12000, "Expired", [F_])]
    deals += [_deal(201 + i, B1, 5000) for i in range(4)]       # Buyer 1 has 4 OTHER partners  -> weight 1.0
    deals += [_deal(205, B2, 5000)]                              # Buyer 2 has 1 other partner   -> weight 0.333
    deals += [_deal(206, B3, 5000), _deal(207, B3, 5000)]        # Buyer 3 has 2 other partners  -> weight 0.667
    idx = build_index(deals)
    r = compute_trust_score(F_, idx, answered_24h=8, received=10)
    assert r["shown"] and abs(r["C"] - 0.5556) < 1e-3, r["C"]
    assert abs(r["score"] - 62.9) < 0.05, r["score"]
    assert r["backed_by"] == 2 and len(r["vouchers"]) == 3

    # ---- nobody wrote to this user (e.g. a buyer): neutral R, same scale as farmers ----
    rn = compute_trust_score(F_, idx)
    assert rn["R"] is None and rn["R_used"] == R_NEUTRAL and abs(rn["score"] - (70 * rn["C"] + 30 * R_NEUTRAL)) < 1e-9, rn

    # ---- new user: no number ----
    assert compute_trust_score(999, idx)["shown"] is False
    # ---- Rs 500 deals are never scored ----
    tiny = build_index([_deal(1, 100 + i, 500) for i in range(10)])
    assert compute_trust_score(1, tiny)["n_completed"] == 0
    # ---- one loyal buyer = one vote (no penalty per deal, but one voice) ----
    loyal = [_deal(1, 50, 10000) for _ in range(10)] + [_deal(50, 300 + i, 5000) for i in range(3)]   # buyer 50 is credible
    r1 = compute_trust_score(1, build_index(loyal), 10, 10)
    assert r1["backed_by"] == 1 and abs(r1["C"] - 0.6) < 1e-3, r1["C"]
    # ---- ten different credible buyers ----
    many = []
    for i in range(10):
        many += [_deal(1, 50 + i, 10000)] + [_deal(50 + i, 400 + 10 * i + k, 5000) for k in range(3)]
    r10 = compute_trust_score(1, build_index(many), 10, 10)
    assert r10["backed_by"] == 10 and abs(r10["C"] - 12 / 14) < 1e-3, r10["C"]
    assert r10["score"] > r1["score"]
    # ---- isolated fake vouchers count little and trigger the Admin flag ----
    fake = build_index([_deal(1, 900 + i, 2000) for i in range(3)])
    rf = compute_trust_score(1, fake)
    assert abs(rf["C"] - (0.6 + 2) / (0.6 + 4)) < 1e-3 and rf["flag_isolated"] is True, rf
    # ---- an expired deal blamed on the OTHER party does not hurt this user ----
    base = [_deal(1, 50 + i, 10000) for i in range(3)] + [_deal(50 + i, 300 + 3 * i + k, 5000) for i in range(3) for k in range(3)]
    s0 = compute_trust_score(1, build_index(base))["score"]
    s1 = compute_trust_score(1, build_index(base + [_deal(1, 77, 10000, "Expired", [77])]))["score"]
    assert abs(s0 - s1) < 1e-9
    # ---- ... but one blamed on this user does ----
    s2 = compute_trust_score(1, build_index(base + [_deal(1, 77, 10000, "Expired", [1])]))["score"]
    assert s2 < s0
    # ---- dispute penalty is capped at 30 ----
    assert compute_trust_score(1, build_index(many), 10, 10, disputes_lost=5)["D"] == 30
    # ---- cluster flag: 6 fakes that trade with each other and vouch for user 1 ----
    ring = list(range(700, 706))
    cl = [_deal(1, f, 2000) for f in ring]
    for k, f in enumerate(ring):
        for j in range(1, 4):
            cl.append(_deal(f, ring[(k + j) % 6], 2000))
    rc = compute_trust_score(1, build_index(cl))
    assert rc["flag_cluster"] is True and rc["tight"] == 6 and rc["flag_isolated"] is False, rc
    # ---- ... but honest vouchers with broad, separate networks do not trigger it ----
    assert compute_trust_score(1, build_index(many), 10, 10)["flag_cluster"] is False
    # ---- price plausibility flag ----
    assert price_outlier(500, 2000) is True and price_outlier(2100, 2000) is False and price_outlier(6000, 2000) is True
    assert price_outlier(None, 2000) is False
    print("trust_score.py self-tests passed (worked example: C = %.4f, score = %.1f)" % (r["C"], r["score"]))


if __name__ == "__main__":
    _self_test()
