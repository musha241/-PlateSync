# PlateSync Security Audit Report

**Assessment date:** 2026-11-26  
**Assessment type:** Read-only source review followed by isolated regression testing  
**Status:** Three confirmed findings remediated; regression tests pass

## 1. Executive Summary

The initial source review identified three confirmed security weaknesses: the password-reset endpoint returned usable reset credentials to unauthenticated callers, the application fell back to a source-controlled JWT signing key, and deactivating an assigned manager did not revoke that manager's write authorization. All three findings were fixed. Production settings now fail closed when secrets or specific allowed hosts are missing, and production password reset sends credentials by email instead of returning them in the API response.

Five focused regression tests passed using Django's isolated test database. No existing SQLite data was used or changed. Real SMTP delivery, deployment infrastructure, and the broader untested areas listed below still require verification.

## 2. Project Architecture Overview

The project contains a React/Vite frontend and a FastAPI API. The API uses Django for ORM models, authentication users, settings, and migrations, with SQLite configured as the database. The frontend stores its bearer token in `localStorage`. Authorization for business-data changes is enforced by API handlers and monthly manager assignments.

No machine-learning implementation was found in the reviewed project source.

## 3. Testing Scope

Reviewed application source and configuration relevant to authentication, authorization, data handling, frontend auth state, deployment settings, models, and dependencies. No external system was targeted. No production or development database contents were inspected.

## 4. Testing Methodology

The initial review was static and read-only. Remediation was then tested with synthetic users and Django's temporary test database. The test plan was:

1. Use a disposable test database and synthetic users only.
2. Verify password-reset responses and reset-token delivery using a test mail backend.
3. Verify startup and token verification with absent, configured, and legacy secret environment variables.
4. Assign a synthetic manager, deactivate that member, and test that write operations are denied.
5. Test role restrictions and finalized-month behavior with synthetic records.
6. Test financial input validation and aggregation using isolated fixtures.
7. Re-run only targeted regression tests after fixes.

No tests were run against the existing user database, and the app-wide reset endpoint was not used.

## 5. Tools Used

- Read-only source review by the security-review agent.
- Django `TransactionTestCase` with FastAPI `TestClient` and synthetic accounts.
- Subprocess configuration checks using synthetic environment settings.
- No dynamic scanner, dependency scanner, external service, or existing database inspection was used.

## 6. Authentication Security Results

### Confirmed finding A-01: Reset credentials disclosed by public endpoint

- **Severity:** Critical
- **Affected files/endpoints:** [`backend/api/main.py`](backend/api/main.py), `POST /api/auth/forgot` and `POST /api/auth/reset`
- **Evidence:** The original [`forgot`](backend/api/main.py) handler included the UID and reset token in its unauthenticated response; [`reset`](backend/api/main.py) accepts those values and changes the password.
- **Impact:** A requester who knows a user's email can obtain the reset token and change that user's password without controlling the mailbox.
- **Recommended fix:** Deliver reset tokens only through a verified out-of-band channel. If development responses need to expose tokens, explicitly restrict that behavior to development and fail closed in production.
- **Resolution:** Fixed. Development responses expose codes only when `DEBUG` is explicitly enabled. Production sends the UID and reset code through configured email; missing email configuration returns HTTP 503 without disclosing whether an account exists.
- **Test status:** Regression-tested using a mocked mail sender. The reset response contains neither UID nor token, and the emailed values can reset the synthetic account. Live SMTP delivery was not tested.

### Confirmed finding A-02: Fixed JWT signing-key fallback

- **Severity:** Critical when the application is deployed without an explicit secret
- **Affected files:** [`backend/config/settings.py`](backend/config/settings.py), [`backend/api/main.py`](backend/api/main.py)
- **Evidence:** The original [`settings.py`](backend/config/settings.py) used a source-controlled fallback when neither secret environment variable was set. [`token_for`](backend/api/main.py) and [`current_user`](backend/api/main.py) sign and verify HS256 tokens using `settings.SECRET_KEY`.
- **Impact:** Anyone who knows the source-controlled fallback can forge a token for an active account, including a privileged account.
- **Recommended fix:** Require a unique secret in production and refuse unsafe startup when it is missing. Keep any local development fallback isolated from production configuration.
- **Resolution:** Fixed. `DEBUG` defaults to false. Production startup requires a 32-byte secret and an explicit, non-wildcard `ALLOWED_HOSTS` list. The legacy secret environment variable remains supported; the source fallback is limited to explicit development mode.
- **Test status:** Regression-tested for absent secrets, absent hosts, wildcard hosts, valid production configuration, safe defaults, and legacy-key compatibility.

Other authentication properties—including reset-token expiry, password hashing, logout, brute-force resistance, and session handling—were not dynamically tested.

## 7. Authorization and Role-Based Access Control Results

### Confirmed finding A-03: Deactivated manager retains write authorization

- **Severity:** Medium
- **Affected files:** [`backend/api/main.py`](backend/api/main.py), [`backend/core/models.py`](backend/core/models.py)
- **Evidence:** The original [`manager_of`](backend/api/main.py) and [`require_manage`](backend/api/main.py) did not require the assigned manager's member record to be active. [`remove_member`](backend/api/main.py) only set `is_active` to false and left the manager assignment intact. The status field is [`Member.is_active`](backend/core/models.py).
- **Impact:** A deactivated member whose linked account remains active can continue making manager-authorized changes for the assigned month.
- **Recommended fix:** Require an active linked member in manager authorization and revoke assignments when deactivating members. Decide separately whether the linked login should also be disabled.
- **Resolution:** Fixed. Manager authorization now requires an active member, and member deactivation clears monthly manager assignments.
- **Test status:** Regression-tested: inactive assigned members are denied writes, and admin deactivation removes the manager assignment.

Other role and object-level permissions were not dynamically tested. Frontend hiding of controls is not treated as a security boundary.

## 8. API Security Results

The password-reset issue above is confirmed and remediated. No dynamic endpoint enumeration, malformed-input tests, or injection tests were run. SQL injection, XSS, mass assignment, rate limiting, error disclosure, and method handling therefore remain unverified rather than passed.

## 9. Financial Data Integrity Results

No financial records were read or changed. Financial formulas, transaction concurrency, duplicate submissions, and finalized-month protections were not dynamically verified. Use synthetic fixtures in an isolated test database for this testing.

## 10. Frontend Security Results

The frontend stores bearer tokens in `localStorage`, which means any successful same-origin script injection could access them. No XSS vulnerability was confirmed in this review. Rendering behavior, browser console output, URL handling, and route protection were not dynamically tested.

## 11. Django Security Results

### Production configuration

The initial review found `DEBUG = True` and `ALLOWED_HOSTS = ["*"]` hardcoded. This has been fixed: both are environment-driven, production defaults to `DEBUG = False`, and production requires a specific host list and secret. Local development instructions explicitly enable `DEBUG`. Configuration behavior is covered by regression tests.

The source-controlled secret fallback is separately recorded as finding A-02.

## 12. SQLite Security Results

The configured database is SQLite. The database file was not inspected, copied, backed up, or modified. File permissions, existing data integrity, and backup handling remain unverified.

## 13. Machine Learning Security Results

No ML model loading, training, inference, or ML API implementation was identified in the reviewed source. ML security tests were not applicable to the code found.

## 14. Dependency and Configuration Audit Results

Dependency manifests were identified, but no dependency vulnerability scanner or package-registry lookup was run. Python dependencies use broad minimum-version requirements; no specific vulnerable package is confirmed. Frontend dependency risk remains unverified.

## 15. Vulnerability Summary

| ID | Severity | Finding | Confidence | Status |
|---|---|---|---|---|
| A-01 | Critical | Public password-reset endpoint returned usable reset credentials | 10/10 | Fixed; regression-tested |
| A-02 | Critical | Source-controlled JWT signing-key fallback | 9/10 | Fixed; configuration-tested |
| A-03 | Medium | Deactivated manager retained write authorization | 9/10 | Fixed; regression-tested |

No CVSS 4.0 scores are assigned because a verified vector and deployment context were not established.

## 16. Detailed Findings

The three confirmed findings, their code evidence, impact, fixes, and regression results are documented in sections 6 and 7. Production debug/host defaults were also corrected.

## 17. Recommended Fixes

1. **Done:** Restrict reset-token disclosure to explicit development mode; send production reset credentials by configured email.
2. **Done:** Require an explicit production signing key of at least 32 bytes and fail startup when it is absent.
3. **Done:** Require an active member for manager authorization and clear assignments on deactivation.
4. **Done:** Make `DEBUG` and `ALLOWED_HOSTS` environment-driven and fail closed on unsafe production configuration.
5. **Done:** Add isolated regression tests for these changes.

## 18. Retesting Results

Command run: `DEBUG=true python manage.py test core.tests --verbosity=2`. Result: **5 tests passed**. `python manage.py check`, `python manage.py makemigrations --check`, and `npm run build` also passed. Dynamic tests used Django's temporary test database. SMTP delivery, live deployment settings, financial-integrity cases, and other untested areas remain pending.

## 19. Remaining Risks and Untested Areas

- Live application servers and SMTP credentials were not used; regression tests exercised the API in-process with synthetic test users.
- No database contents, file permissions, or backup practices were inspected.
- No dependency CVE scan was performed.
- TLS termination, deployment environment variables, network exposure, and the optional Django admin's exposure were not verified.
- Rate limiting, CSRF behavior, security headers, and detailed financial invariants remain unverified.

## 20. Final Security Assessment

The initial review found two critical authentication weaknesses and one medium authorization weakness. All three were remediated and covered by focused regression tests; unsafe production defaults were also corrected. This assessment is not a full penetration test and does not certify the application as secure or production-ready. Configure production secrets, allowed hosts, and email, then verify SMTP and deployment behavior in the target environment.
