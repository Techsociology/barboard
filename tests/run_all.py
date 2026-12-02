"""Run every BarBoard test file and print one summary.

    python tests/run_all.py            # everything
    python tests/run_all.py overtime   # only files whose name contains "overtime"
    python tests/run_all.py -v         # also show each test's full output

Each test file is its own script (own temp database, nothing touches real data).
Exit code is 0 only if every file passes, so CI can fail on it.
"""
import os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TIMEOUT = 300   # seconds per file


def main(argv):
    verbose = "-v" in argv
    words = [a for a in argv if not a.startswith("-")]
    files = sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py"))
    if words:
        files = [f for f in files if any(w in f for w in words)]
    if not files:
        print("No test files matched.")
        return 1

    env = {k: v for k, v in os.environ.items() if not k.startswith("BARBOARD_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    rows, failed = [], False
    for f in files:
        t0 = time.time()
        try:
            p = subprocess.run([sys.executable, os.path.join(HERE, f)], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=TIMEOUT)
            out, code = p.stdout + p.stderr, p.returncode
        except subprocess.TimeoutExpired as e:
            out, code = (e.stdout or "") if isinstance(e.stdout, str) else "", -1
            out += f"\nTIMED OUT after {TIMEOUT}s"
        m = re.findall(r"(\d+)/(\d+) passed", out)
        result = f"{m[-1][0]}/{m[-1][1]}" if m else "no result"
        ok = code == 0 and bool(m) and m[-1][0] == m[-1][1]
        failed |= not ok
        rows.append((f, result, ok, time.time() - t0))
        if not ok or verbose:
            print(f"\n===== {f} =====")
            lines = out.splitlines()
            shown = lines if verbose else [l for l in lines if not l.startswith("PASS ")][-40:]
            print("\n".join(shown))

    print("\n" + "-" * 52)
    for f, result, ok, secs in rows:
        print(f"{'ok  ' if ok else 'FAIL'}  {f:<26} {result:>9}  {secs:5.1f}s")
    print("-" * 52)
    print("ALL PASSED" if not failed else "SOME TESTS FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
