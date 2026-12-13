# Acceptance scenarios: Cognito login, email invites, and root-admin bootstrap.
# Sources: docs/plans/55-cognito-login-invites.md section 4 (Gherkin delta
# APPROVED at human gate 2026-12-13, section 8 Q6); Plan 55 sections D1/D2/D4/D5
# (pool is the sole identity store, ID token pin, bootstrap script, admin
# invites endpoint); DONT-MODIFY-desafio-agentic-payments-x402.md L48a/L48b/L48c.
# This file is written verbatim from Plan 55 section 4 by slice A setup before
# coding starts (ADR 0005: frozen human acceptance before coding). Zero-delta
# is expected on ACC-001..071; only new behavior gets the ids below.

Feature: Cognito login and email invites
  As an invited user or a root admin
  I want Cognito login and admin-sent email invites
  So that only invited users can sign in and only admins can invite others

  @ACC-072
  Scenario: Unauthenticated POST /admin/invites is rejected with no Cognito call and no user created
    When an unauthenticated client posts to POST /admin/invites
    Then the response is HTTP 401
    And no Cognito call is made and no user is created

  @ACC-073
  Scenario: Invited non-admin user POST /admin/invites is rejected with no user created
    Given an invited non-admin authenticated user
    When the non-admin client posts to POST /admin/invites
    Then the response is HTTP 403
    And no user is created

  @ACC-074
  Scenario: Admin invites a new email and the pool holds the invited user
    Given an authenticated admin user in the Admins group
    When the admin client posts a new email to POST /admin/invites
    Then the response is HTTP 201 with status invited
    And the pool holds the invited user via the fake Cognito seam
    And an invite is sent via Cognito

  @ACC-075
  Scenario: Admin re-invites an existing user and the invite is resent idempotently
    Given an authenticated admin user in the Admins group
    And an existing invited user with the submitted email
    When the admin client posts that email to POST /admin/invites
    Then the response is HTTP 200 with status invite_resent
    And no duplicate user is created and no error is returned

  @ACC-076
  Scenario: Invited user's first sign-in is forced through new-password before any chat token is usable
    Given an invited user who has not yet set a password
    When the invited user signs in for the first time
    Then the sign-in is forced through new-password (NEW_PASSWORD_REQUIRED)
    And no POST /chat token is usable before the new password is set

  @ACC-077
  Scenario: Sign-out or expired session returns the UI to sign-in and chat is unreachable without a fresh login
    Given an authenticated session in the web UI
    When the user signs out or the session expires
    Then the UI returns to the sign-in screen
    And chat is unreachable without a fresh login
    And the backend HTTP 401 remains the truth

  @ACC-078
  Scenario: Seller offer and payment routes remain reachable with no Cognito token
    When a client calls a seller offer or payment route with no Cognito token
    Then the seller route remains reachable with no Cognito token
    And no Cognito authentication is required on the seller surface
