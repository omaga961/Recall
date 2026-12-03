"""Attack day (spec §15, §21 step 8): try every row of the security table against a running
Recall, using two throwaway accounts that delete themselves at the end.

    python scripts/attack_day.py https://recall-w3k7.onrender.com

Gentle on purpose: no load testing, at most 6 login attempts (on our own test account) and
one oversized upload. Prints a Markdown table of what was tried and what came back.
"""

import base64
import json
import re
import secrets
import sys

import httpx

PASSWORD = "attack-day-" + secrets.token_hex(6)
TOKEN_RE = re.compile(r'name="csrf-token" content="([^"]+)"')

results: list[tuple[str, str, str, bool]] = []


def check(row: str, attack: str, observed: str, ok: bool) -> None:
    results.append((row, attack, observed, ok))
    print(f"{'PASS' if ok else 'FAIL'} | {row} | {attack} | {observed}")


def token(client: httpx.Client, path: str = "/dashboard") -> str:
    return TOKEN_RE.search(client.get(path).text).group(1)


def register(client: httpx.Client, email: str) -> None:
    r = client.post(
        "/register",
        data={
            "email": email,
            "password": PASSWORD,
            "password_confirm": PASSWORD,
            "timezone": "Asia/Beirut",
            "csrf_token": token(client, "/register"),
        },
        follow_redirects=False,
    )
    if r.status_code != 303:
        raise RuntimeError(f"register {email}: {r.status_code}")


def new_deck(client: httpx.Client, name: str) -> int:
    r = client.post(
        "/decks", data={"name": name, "csrf_token": token(client, "/decks")}, follow_redirects=False
    )
    return int(r.headers["location"].rsplit("/", 1)[1])


def new_card(client: httpx.Client, deck: int, front: str, back: str) -> int:
    client.post(
        f"/decks/{deck}/cards",
        data={"front": front, "back": back, "csrf_token": token(client, f"/decks/{deck}")},
    )
    return client.get(f"/api/decks/{deck}/queue").json()["cards"][0]["id"]


def delete_account(client: httpx.Client, email: str) -> int:
    return client.post(
        "/settings",
        data={
            "action": "delete_account",
            "confirm_email": email,
            "csrf_token": token(client, "/settings"),
        },
        follow_redirects=False,
    ).status_code


def main(base: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    tag = secrets.token_hex(3)
    alice_email, bob_email = f"attack-alice-{tag}@example.com", f"attack-bob-{tag}@example.com"
    alice = httpx.Client(base_url=base, timeout=60)
    bob = httpx.Client(base_url=base, timeout=60)
    try:
        register(alice, alice_email)
        register(bob, bob_email)
        xss = "<script>alert(1)</script>"
        deck = new_deck(alice, f"Alice private {xss}")
        card = new_card(alice, deck, f"Q {xss}", "A <img src=x onerror=alert(1)>")

        # 1 · Stolen database: checked separately against the database itself (see report).

        # 2 · SQL injection. Render's Cloudflare edge already blocks the most famous payloads
        # (they never reach Recall: no X-Request-ID). These variants DO reach the app, which is
        # what this row must prove; X-Request-ID shows our own code answered.
        r = alice.get(f"/decks/{deck}", params={"q": "' OR 1=1 --"})
        check(
            "2 SQL injection (edge)",
            "search `' OR 1=1 --`",
            f"{r.status_code} from {r.headers.get('server')}, never reached Recall",
            r.status_code == 403 and "x-request-id" not in r.headers,
        )
        payloads = ["x' OR 'a'='a", "1' or '1'='1", "'; select 1; --", "%' --"]
        searches = [alice.get(f"/decks/{deck}", params={"q": q}) for q in payloads]
        ok = all(
            r.status_code == 200 and "x-request-id" in r.headers and "No cards match" in r.text
            for r in searches
        )
        check(
            "2 SQL injection",
            f"search for {len(payloads)} injection strings",
            f"{[r.status_code for r in searches]}, reached Recall, matched nothing",
            ok,
        )
        anon = httpx.Client(base_url=base, timeout=60)
        logins = [
            anon.post(
                "/login",
                data={
                    "email": alice_email[:-4] + q,
                    "password": q,
                    "csrf_token": token(anon, "/login"),
                },
                follow_redirects=False,
            )
            for q in payloads
        ]
        ok = all(r.status_code == 400 and "x-request-id" in r.headers for r in logins)
        check(
            "2 SQL injection",
            "log in with injection strings as email and password",
            f"{[r.status_code for r in logins]}, nobody logged in",
            ok,
        )

        # 3 · Broken authorisation (IDOR): Bob against every one of Alice's routes
        btok = token(bob)
        attempts = {
            "view deck": bob.get(f"/decks/{deck}"),
            "study page": bob.get(f"/decks/{deck}/study"),
            "queue API": bob.get(f"/api/decks/{deck}/queue"),
            "rename deck": bob.post(
                f"/decks/{deck}/edit", data={"name": "pwned", "csrf_token": btok}
            ),
            "delete deck": bob.post(
                f"/decks/{deck}/delete", data={"confirm": "yes", "csrf_token": btok}
            ),
            "add card": bob.post(
                f"/decks/{deck}/cards", data={"front": "x", "back": "y", "csrf_token": btok}
            ),
            "edit card page": bob.get(f"/cards/{card}/edit"),
            "edit card": bob.post(
                f"/cards/{card}/edit", data={"front": "x", "back": "y", "csrf_token": btok}
            ),
            "delete card": bob.post(f"/cards/{card}/delete", data={"csrf_token": btok}),
            "review card": bob.post(
                f"/api/cards/{card}/review",
                json={"grade": "easy", "card_version": 1},
                headers={"X-CSRF-Token": btok},
            ),
            "export CSV": bob.get(f"/decks/{deck}/export.csv"),
            "import CSV": bob.post(
                f"/decks/{deck}/import",
                data={"csrf_token": btok},
                files={"file": ("x.csv", b"front,back\nspam,spam\n", "text/csv")},
            ),
            "AI generate page": bob.get(f"/decks/{deck}/generate"),
            "AI save": bob.post(
                f"/decks/{deck}/generate/save",
                data={"front": "x", "back": "y", "keep": "0", "csrf_token": btok},
            ),
        }
        codes = {name: r.status_code for name, r in attempts.items()}
        leaked = [name for name, r in attempts.items() if "Alice private" in r.text]
        still_there = alice.get(f"/decks/{deck}").status_code == 200
        q = alice.get(f"/api/decks/{deck}/queue").json()["cards"]
        untouched = still_there and len(q) == 1 and q[0]["version"] == 1
        check(
            "3 IDOR",
            f"Bob → {len(codes)} of Alice's routes",
            "all 404" if set(codes.values()) == {404} else json.dumps(codes),
            set(codes.values()) == {404} and not leaked and untouched,
        )

        # 4 · XSS
        pages = {
            "deck list": alice.get("/decks").text,
            "deck page": alice.get(f"/decks/{deck}").text,
            "card edit": alice.get(f"/cards/{card}/edit").text,
        }
        raw = [name for name, html in pages.items() if xss in html or "<img src=x" in html]
        escaped = all("&lt;script&gt;" in html for html in pages.values())
        study_js = alice.get("/static/js/study.js").text
        check(
            "4 XSS",
            "`<script>` / `<img onerror>` in deck and card text",
            "escaped on every page; study.js uses textContent only",
            not raw and escaped and "innerHTML" not in study_js.replace("never innerHTML", ""),
        )

        # 5 · CSRF
        r1 = alice.post(f"/decks/{deck}/delete", data={"confirm": "yes"})
        r2 = alice.post(f"/decks/{deck}/delete", data={"confirm": "yes", "csrf_token": "forged"})
        r3 = alice.post(f"/api/cards/{card}/review", json={"grade": "good", "card_version": 1})
        r4 = alice.post(
            f"/decks/{deck}/delete",
            data={"confirm": "yes"},
            headers={"Origin": "https://evil.example", "Referer": "https://evil.example/"},
        )
        codes = [r1.status_code, r2.status_code, r3.status_code, r4.status_code]
        check(
            "5 CSRF",
            "delete deck with no / forged token; fetch without header; cross-site form",
            f"{codes}",
            codes == [403, 403, 403, 403] and alice.get(f"/decks/{deck}").status_code == 200,
        )

        # 6 · Session theft
        fresh = httpx.Client(base_url=base, timeout=60)
        r = fresh.get("/login")
        cookie = r.headers.get("set-cookie", "")
        flags = {f: f in cookie.lower() for f in ("httponly", "secure", "samesite=lax")}
        before = fresh.cookies.get("recall_session")
        fresh.post(
            "/login",
            data={"email": alice_email, "password": PASSWORD, "csrf_token": token(fresh, "/login")},
            follow_redirects=False,
        )
        after = fresh.cookies.get("recall_session")
        payload = json.loads(base64.b64decode(after.split(".")[0] + "==").decode())
        check(
            "6 Session theft",
            "inspect the cookie; log in and compare",
            f"flags {flags}; payload keys {sorted(payload)}; "
            f"new cookie on login: {before != after}",
            all(flags.values())
            and set(payload) <= {"user_id", "csrf_token", "flashes"}
            and before != after,
        )

        # 7 · Brute-force login (on Bob's own test account)
        brute = httpx.Client(base_url=base, timeout=60)
        codes = []
        for _ in range(6):
            r = brute.post(
                "/login",
                data={
                    "email": bob_email,
                    "password": "wrong-password-x",
                    "csrf_token": token(brute, "/login"),
                },
            )
            codes.append(r.status_code)
        r = brute.post(
            "/login",
            data={"email": bob_email, "password": PASSWORD, "csrf_token": token(brute, "/login")},
        )
        check(
            "7 Brute force",
            "6 wrong passwords, then the right one",
            f"{codes} then {r.status_code}",
            codes == [400] * 5 + [429] and r.status_code == 429,
        )

        # 9 · Error leaks: a NUL byte, which Postgres TEXT can't store
        r = alice.post("/decks", data={"name": "nul\x00byte", "csrf_token": token(alice, "/decks")})
        # Internals that must never reach the user (the friendly message may say "NUL").
        leak = any(w in r.text for w in ("Traceback", "psycopg", "DataError", "0x00"))
        rid = re.search(r"<code>([0-9a-f]{8})</code>", r.text)
        check(
            "9 Error leaks",
            "deck name containing a NUL byte (500 before the P15 fix)",
            f"{r.status_code}"
            + (f", error id {rid.group(1)}" if rid else "")
            + (", LEAKS DETAILS" if leak else ""),
            r.status_code == 400 and not leak,
        )

        # 11 · Uploads
        r = alice.post(
            f"/decks/{deck}/import",
            data={"csrf_token": token(alice, f"/decks/{deck}/import")},
            files={"file": ("big.csv", b"x" * (5 * 1024 * 1024), "text/csv")},
        )
        r2 = alice.post(
            f"/decks/{deck}/import",
            data={"csrf_token": token(alice, f"/decks/{deck}/import")},
            files={"file": ("evil.csv", b"MZ\x90\x00\x03\x00\x00\x00", "text/csv")},
        )
        check(
            "11 Uploads",
            "5 MB CSV; a program renamed to .csv",
            f"{r.status_code}; {r2.status_code}",
            r.status_code == 413 and r2.status_code == 400,
        )

        # 12 · Clickjacking and sniffing
        h = alice.get("/").headers
        want = {
            "x-frame-options": "DENY",
            "x-content-type-options": "nosniff",
            "referrer-policy": "same-origin",
        }
        got = {k: h.get(k) for k in want}
        no_framing = "frame-ancestors 'none'" in h.get("content-security-policy", "")
        check(
            "12 Clickjacking/sniffing",
            "read the response headers",
            f"{got}; CSP frame-ancestors 'none': {no_framing}",
            got == want and no_framing,
        )
    finally:
        cleanup = [delete_account(alice, alice_email), delete_account(bob, bob_email)]
        print(f"cleanup: both test accounts deleted ({cleanup})")

    print("\n| Row | Attack | Observed | Result |\n|---|---|---|---|")
    for row, attack, observed, ok in results:
        print(f"| {row} | {attack} | {observed} | {'✅' if ok else '❌'} |")
    return 0 if all(ok for *_, ok in results) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/attack_day.py <base-url>")
    sys.exit(main(sys.argv[1].rstrip("/")))
