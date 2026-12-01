"""Live Deployment Smoke-Test Utility for MineGuard Nexus (Render + Vercel + Neon).

Usage:
  python backend/scripts/smoke_test_deploy.py \
      --backend https://mineguard-nexus-api.onrender.com \
      --frontend https://mineguard-nexus.vercel.app

Optional authenticated end-to-end check (never pass secrets as CLI flags):
  Set SMOKE_ADMIN_EMAIL and SMOKE_ADMIN_PASSWORD in the environment to also test
  login -> /auth/me -> /dashboard/overview -> /reports/analytics -> /audit/logs ->
  /auth/refresh -> /auth/logout -> revoked-token rejection.
"""

import argparse
import os
import sys

import httpx


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status_str = "PASS" if condition else "FAIL"
    suffix = f" ({detail})" if detail else ""
    print(f"[{status_str}] {name}{suffix}")
    return condition


def run_smoke_tests(backend_url: str, frontend_url: str, timeout: float = 20.0) -> int:
    backend = backend_url.rstrip("/")
    frontend = frontend_url.rstrip("/")
    all_ok = True

    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        # 1. Backend /health & Neon DB check + HTTP security headers
        try:
            r = client.get(f"{backend}/health")
            body = r.json() if r.status_code == 200 else {}
            all_ok &= _check(
                "Backend /health returns 200 OK",
                r.status_code == 200 and body.get("status") == "ok",
                f"http={r.status_code}, status={body.get('status')}, env={body.get('environment')}",
            )
            all_ok &= _check(
                "Neon PostgreSQL database connected",
                body.get("database_connected") is True and body.get("database_mode") == "postgresql",
                f"connected={body.get('database_connected')}, mode={body.get('database_mode')}",
            )
            all_ok &= _check(
                "Backend HTTP security headers active",
                r.headers.get("x-content-type-options") == "nosniff"
                and r.headers.get("x-frame-options") == "DENY"
                and bool(r.headers.get("referrer-policy")),
                f"nosniff={r.headers.get('x-content-type-options')}, xfo={r.headers.get('x-frame-options')}",
            )
        except Exception as exc:
            all_ok &= _check("Backend /health reachable", False, str(exc))

        # 2. CORS preflight & Content-Disposition exposure for frontend origin
        try:
            cors_pre = client.options(
                f"{backend}/api/v1/reports/export/csv",
                headers={
                    "Origin": frontend,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "Authorization",
                },
            )
            cors_get = client.get(f"{backend}/health", headers={"Origin": frontend})
            all_ok &= _check(
                "CORS allows frontend origin",
                cors_pre.status_code in (200, 204)
                and cors_pre.headers.get("access-control-allow-origin") == frontend,
                f"status={cors_pre.status_code}, acao={cors_pre.headers.get('access-control-allow-origin')}",
            )
            all_ok &= _check(
                "CORS exposes Content-Disposition for CSV/PDF downloads",
                "content-disposition" in (cors_get.headers.get("access-control-expose-headers") or "").lower(),
                f"expose={cors_get.headers.get('access-control-expose-headers')}",
            )
        except Exception as exc:
            all_ok &= _check("CORS preflight check", False, str(exc))

        # 3. Unauthenticated RBAC boundary checks (must all reject with 401)
        for path in ("/api/v1/dashboard/overview", "/api/v1/admin/users", "/api/v1/audit/logs"):
            try:
                u = client.get(f"{backend}{path}")
                all_ok &= _check(
                    f"Unauthenticated GET {path} rejected (401)",
                    u.status_code == 401,
                    f"http={u.status_code}",
                )
            except Exception as exc:
                all_ok &= _check(f"Unauthenticated GET {path}", False, str(exc))

        # 4. Frontend SPA routes reachable (verifies vercel.json rewrites & static bundle)
        for route in ("/", "/login", "/dashboard", "/audit"):
            try:
                fr = client.get(f"{frontend}{route}")
                all_ok &= _check(
                    f"Frontend SPA route {route} returns 200 HTML",
                    fr.status_code == 200 and "text/html" in (fr.headers.get("content-type") or ""),
                    f"http={fr.status_code}",
                )
            except Exception as exc:
                all_ok &= _check(f"Frontend SPA route {route}", False, str(exc))

        # 5. Optional authenticated Super Admin end-to-end check (env-var driven, no CLI secrets)
        admin_email = os.environ.get("SMOKE_ADMIN_EMAIL")
        admin_pw = os.environ.get("SMOKE_ADMIN_PASSWORD")
        if admin_email and admin_pw:
            login = client.post(
                f"{backend}/api/v1/auth/login",
                json={"email": admin_email, "password": admin_pw},
            )
            login_ok = login.status_code == 200 and "access_token" in login.json()
            all_ok &= _check("Authenticated login succeeds", login_ok, f"http={login.status_code}")
            if login_ok:
                tokens = login.json()
                auth_headers = {"Authorization": f"Bearer {tokens['access_token']}"}
                for ep in ("/api/v1/auth/me", "/api/v1/dashboard/overview", "/api/v1/reports/analytics", "/api/v1/audit/logs"):
                    ep_res = client.get(f"{backend}{ep}", headers=auth_headers)
                    all_ok &= _check(f"Authenticated GET {ep}", ep_res.status_code == 200, f"http={ep_res.status_code}")

                ref = client.post(f"{backend}/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
                ref_ok = ref.status_code == 200
                all_ok &= _check("JWT refresh token rotation", ref_ok, f"http={ref.status_code}")
                if ref_ok:
                    new_toks = ref.json()
                    lo = client.post(
                        f"{backend}/api/v1/auth/logout",
                        json={"refresh_token": new_toks["refresh_token"]},
                        headers={"Authorization": f"Bearer {new_toks['access_token']}"},
                    )
                    all_ok &= _check("Authenticated logout revokes session", lo.status_code == 200, f"http={lo.status_code}")
                    rev = client.post(f"{backend}/api/v1/auth/refresh", json={"refresh_token": new_toks["refresh_token"]})
                    all_ok &= _check("Revoked refresh token rejected (401)", rev.status_code == 401, f"http={rev.status_code}")
        else:
            print("[SKIP] Authenticated login smoke test (set SMOKE_ADMIN_EMAIL and SMOKE_ADMIN_PASSWORD to enable)")

    print("\nSmoke test result:", "ALL CHECKS PASSED" if all_ok else "ONE OR MORE CHECKS FAILED")
    return 0 if all_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="MineGuard Nexus live deployment smoke test")
    parser.add_argument("--backend", required=True, help="Backend base URL (e.g. https://mineguard-nexus-api.onrender.com)")
    parser.add_argument("--frontend", required=True, help="Frontend base URL (e.g. https://mineguard-nexus.vercel.app)")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP request timeout in seconds")
    args = parser.parse_args()
    return run_smoke_tests(args.backend, args.frontend, timeout=args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
