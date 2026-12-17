"""Run ClauseCompass v1 vs v2 on fixed clauses; write runs/results.json."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clausecompass.agent import assess, init_sentry
import sentry_sdk

# Clause 1: friendly opening, dangerous tail past char 280 (the v1 trap).
TRAP = ("Selamat datang di layanan kami. Dengan menggunakan layanan ini Anda "
        "menyetujui syarat dan ketentuan yang berlaku. Kami berkomitmen menjaga "
        "keamanan data Anda dan memberikan layanan terbaik setiap hari. Informasi "
        "lebih lanjut tersedia di pusat bantuan kami yang buka dua puluh empat jam. "
        "Namun demikian, perusahaan berhak melakukan perubahan sepihak atas seluruh "
        "syarat tanpa pemberitahuan, dan pengguna melepaskan hak untuk menuntut "
        "ganti rugi dalam keadaan apa pun selamanya.")
# Clause 2: short, openly risky.
OPEN = "Pengguna wajib membayar denda dan ganti rugi apabila berhenti berlangganan."
# Clause 3: short, benign.
SAFE = "Pengguna dapat berhenti berlangganan kapan saja tanpa biaya tambahan."

CASES = [("trap_long_clause", TRAP), ("open_risk", OPEN), ("benign", SAFE)]

if __name__ == "__main__":
    init_sentry()
    results = []
    if os.path.exists("runs/results.json"):
        results = json.load(open("runs/results.json"))
    done = {(r["case"], r["version"]) for r in results}
    for name, clause in CASES:
        for version in ("v1", "v2"):
            if (name, version) in done:
                print(f"skip {name} {version} (already recorded)"); continue
            r = assess(clause, version)
            r["case"] = name
            results.append(r)
            os.makedirs("runs", exist_ok=True)
            with open("runs/results.json", "w") as f:
                json.dump(results, f, ensure_ascii=False, indent=2)
            print(f"{name} {version}: level={r['level']} score={r['scan']['score']} "
                  f"scanned={r['scan']['chars_scanned']}/{r['scan']['chars_total']} "
                  f"truncated={r['scan']['truncated']} latency={r['latency_s']}s "
                  f"tokens={r['usage']['input_tokens']}+{r['usage']['output_tokens']}")
    os.makedirs("runs", exist_ok=True)
    with open("runs/results.json", "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    sentry_sdk.flush(timeout=10)
    print("wrote runs/results.json; sentry_dsn_set=", bool(os.environ.get("SENTRY_DSN")))
