"""Reconstruct a scheme from a case: follow suspicious transactions from the case's accounts.

Label-free. The caller passes only suspicious transactions (scored above a threshold); each walk
uses only transactions before the case's cut-off, which keeps the reconstruction point-in-time.
"""
from collections import defaultdict, deque

def suspicious_component(seed_accounts, suspicious_txns):
    """Suspicious transactions connected to any seed account through other suspicious transactions.

    suspicious_txns: pandas DataFrame with transaction_id, src_account_id, dst_account_id, timestamp.
    Simple version that builds a graph per call; use build_adjacency + component_before for many cases.
    """
    import networkx as nx
    g = nx.Graph()
    g.add_edges_from(zip(suspicious_txns["src_account_id"], suspicious_txns["dst_account_id"]))
    accounts = set()
    for a in seed_accounts:
        if a in g:
            accounts |= nx.node_connected_component(g, a)
    mask = suspicious_txns["src_account_id"].isin(accounts) & suspicious_txns["dst_account_id"].isin(accounts)
    return suspicious_txns[mask]


def build_adjacency(txns):
    """Account -> list of (other account, transaction_id, timestamp in ns), built once per pool."""
    adj = defaultdict(list)
    ts_ns = txns["timestamp"].values.astype("datetime64[ns]").astype("int64")
    for tid, s, d, t in zip(txns["transaction_id"].values, txns["src_account_id"].values,
                            txns["dst_account_id"].values, ts_ns):
        adj[s].append((d, tid, t))
        adj[d].append((s, tid, t))
    return adj


def component_before(seed_accounts, adj, as_of_ns, max_txns=5000):
    """Transaction IDs reachable from the seed accounts through transactions before as_of.

    Returns (transaction IDs, truncated); truncated is True if the walk hit max_txns.
    """
    seen, found, queue = set(), set(), deque()
    for a in seed_accounts:
        if a in adj:
            seen.add(a)
            queue.append(a)
    while queue:
        a = queue.popleft()
        for b, tid, t in adj[a]:
            if t >= as_of_ns:
                continue
            found.add(tid)
            if len(found) >= max_txns:
                return found, True
            if b not in seen:
                seen.add(b)
                queue.append(b)
    return found, False