"""Can concurrent writers fork the chain? SQLite could not. Prove Lance cannot either.

This is the acceptance gate for the move to Lance, and it is the one that could
have failed. Lance REBASES concurrent appends: two processes that both read
version 1, both build a row chaining onto that head and both commit with
`read_version=1` both succeed, and the chain forks. That was measured before this
was written, which is why `lake.chain_append` holds an flock across
read-head, compute-hash and commit instead of trusting the store.

Run it after any change to the ledger or the lake:

    python3 tests/test_chain_concurrency.py
"""
import multiprocessing as mp, os, sys, tempfile, threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# This suite DESTROYED the production ledger once. The first version used
# os.environ.setdefault, which is a no op because the image already sets the
# path, so the test resolved to the real ledger and rebuilt it with stress rows,
# taking the migrated chain and an erasure certificate with it.
#
# A guard that depends on getting one line right is not a guard. The lake root is
# a directory this process creates, so there is no production path for it to name
# even if the environment says otherwise.
_SANDBOX = tempfile.mkdtemp(prefix="alchemy-fork-test-")
os.environ["LAKE_ROOT"] = _SANDBOX

WRITERS_T, WRITERS_P, EACH = 6, 4, 60
EXPECTED = (WRITERS_T + WRITERS_P) * EACH


def burst(tag, root, n=EACH):
    # Child processes are spawned, not forked, because lance says of itself that
    # it is not fork safe. So the child re-imports and needs the root again.
    os.environ["LAKE_ROOT"] = root
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from app import ledger
    for i in range(n):
        ledger.append("stress.append", None, {"tag": tag, "i": i},
                      actor=ledger.Actor("system", f"w-{tag}", f"writer {tag}"))


if __name__ == "__main__":
    mp.set_start_method("spawn")
    from app import lake, ledger
    assert str(lake.LAKE_ROOT).startswith(_SANDBOX), (
        f"refusing to run: {lake.LAKE_ROOT} is outside this test's own "
        f"directory {_SANDBOX}")

    ts = [threading.Thread(target=burst, args=(f"t{i}", _SANDBOX)) for i in range(WRITERS_T)]
    [t.start() for t in ts]; [t.join() for t in ts]
    # SEPARATE PROCESSES. A threading lock cannot serialise these at all, which
    # is why the lock is an flock on a file both processes can see.
    ps = [mp.Process(target=burst, args=(f"p{i}", _SANDBOX)) for i in range(WRITERS_P)]
    [p.start() for p in ps]; [p.join() for p in ps]

    v = ledger.verify_chain()
    rows = lake.rows(ledger.AUDIT)
    total = len(rows)
    distinct_seq = len({r["seq"] for r in rows})
    distinct_hash = len({r["hash"] for r in rows})
    prevs: dict[str, int] = {}
    for r in rows:
        prevs[r["prev_hash"]] = prevs.get(r["prev_hash"], 0) + 1
    dupe_prev = sum(1 for n in prevs.values() if n > 1)

    print(f"writers          : {WRITERS_T} threads + {WRITERS_P} processes, "
          f"{EACH} appends each = {EXPECTED} expected")
    print(f"rows written     : {total}")
    print(f"distinct seq     : {distinct_seq}   (a fork would repeat a seq)")
    print(f"distinct hash    : {distinct_hash}")
    print(f"forked prev_hash : {dupe_prev}   (a fork = two rows claiming the same parent)")
    print(f"chain verify     : {v}")
    ok = (total == EXPECTED and distinct_seq == EXPECTED and distinct_hash == EXPECTED
          and dupe_prev == 0 and v["intact"])
    print("\n" + (f"PASS  no fork under {WRITERS_T + WRITERS_P} concurrent writers "
                  f"across {WRITERS_P + 1} processes"
                  if ok else "FAIL  the chain forked"))
    sys.exit(0 if ok else 1)
