"""Name the laundering pattern of a case from its money flow, with fixed rules, or say "no clear pattern".

Plain Python, no labels. Each rule needs a minimum of evidence and returns the reason in words. When no rule is met the
answer is NO_PATTERN: a wrong name would steer the investigator, so the rules stay silent rather than guess.

A case is often seen while the scheme is still running, so the name describes the shape visible now. CAN_BE lists the
scheme types that look like this part-way: a fan-out can be the first half of a scatter-gather, for example.
"""
from collections import defaultdict

NO_PATTERN = "NO CLEAR PATTERN"
MIN_FAN = 3             # accounts on the wide side of a fan
MIN_PATHS = 2           # intermediaries in scatter-gather, and accounts on each side of gather-scatter
MIN_SHARE = 0.6         # share of the case's account pairs the pattern must explain
MAX_CYCLE = 12
CAN_BE = {
    "CYCLE": ["CYCLE"], "SCATTER-GATHER": ["SCATTER-GATHER"], "GATHER-SCATTER": ["GATHER-SCATTER"],
    "FAN-OUT": ["FAN-OUT", "SCATTER-GATHER", "GATHER-SCATTER"],
    "FAN-IN": ["FAN-IN", "SCATTER-GATHER", "GATHER-SCATTER"],
    "CHAIN": ["CYCLE", "RANDOM", "STACK"],
    NO_PATTERN: [],
}


def time_ordered_cycle(txns):
    """Longest chain of payments, each later than the one before, that returns to its first account (as account list)."""
    out = defaultdict(list)
    for t, s, d in txns:
        out[s].append((t, d))
    best = []

    def walk(start, node, time, path):
        nonlocal best
        for t, d in out[node]:
            if t < time:
                continue
            if d == start and len(path) >= 3:
                if len(path) > len(best):
                    best = path[:]
            elif d not in path and len(path) < MAX_CYCLE:
                walk(start, d, t, path + [d])

    for s in list(out):
        for t, d in out[s]:
            if d != s:
                walk(s, d, t, [s, d])
    return best


def name_pattern(txns):
    """(pattern, reason) for a case. txns: (timestamp, sender, receiver) rows; self-transfers are ignored."""
    txns = sorted((t, s, d) for t, s, d in txns if s != d)
    first, last = {}, {}                # first and last payment of each sender-receiver pair
    receivers, senders = defaultdict(set), defaultdict(set)
    for t, s, d in txns:
        first.setdefault((s, d), t)
        last[(s, d)] = t
        receivers[s].add(d)
        senders[d].add(s)
    n = len(first)
    if n < MIN_FAN:
        return NO_PATTERN, f"only {n} linked account pair{'s' if n != 1 else ''}: too little to name a pattern"
    enough = lambda pairs: pairs / n >= MIN_SHARE

    cycle = time_ordered_cycle(txns)
    if cycle and enough(len(cycle)):
        return "CYCLE", f"money leaves {cycle[0]} and returns to it through {len(cycle) - 1} other accounts, in time order"

    best = (0, "", "")
    for s in list(receivers):
        for d in list(senders):
            if s != d:
                mid = [m for m in receivers[s] & senders[d] if first[(s, m)] <= last[(m, d)]]
                best = max(best, (len(mid), s, d))
    if best[0] >= MIN_PATHS and enough(2 * best[0]):
        return "SCATTER-GATHER", f"{best[1]} pays {best[0]} accounts, which all pay {best[2]}"

    best = max(((min(len(senders[a]), len(receivers[a])), len(senders[a]) + len(receivers[a]), a)
                for a in set(senders) & set(receivers)), default=(0, 0, ""))
    if best[0] >= MIN_PATHS and enough(best[1]):
        a = best[2]
        return "GATHER-SCATTER", f"{len(senders[a])} accounts pay {a}, which pays {len(receivers[a])} accounts"

    hub = max(receivers, key=lambda a: (len(receivers[a]), a))
    if len(receivers[hub]) >= MIN_FAN and enough(len(receivers[hub])):
        return "FAN-OUT", f"{hub} pays {len(receivers[hub])} accounts"
    hub = max(senders, key=lambda a: (len(senders[a]), a))
    if len(senders[hub]) >= MIN_FAN and enough(len(senders[hub])):
        return "FAN-IN", f"{len(senders[hub])} accounts pay {hub}"
    one_path = len(set(senders) | set(receivers)) == n + 1
    if one_path and all(len(r) == 1 for r in receivers.values()) and all(len(p) == 1 for p in senders.values()):
        return "CHAIN", f"money moves along {n + 1} accounts, one after another"
    return NO_PATTERN, "the money flow does not match one of the known shapes"
