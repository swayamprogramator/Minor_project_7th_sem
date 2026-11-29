import test from "node:test";
import assert from "node:assert/strict";
import { protectedRouteState, validateAuthForm } from "../src/authHelpers.js";

test("protected routes wait for auth restoration before redirecting", () => {
  assert.deepEqual(protectedRouteState("loading", null, "/history?page=2"), { kind: "loading" });
  assert.deepEqual(protectedRouteState("ready", null, "/history?page=2"), { kind: "redirect", to: "/login", from: "/history?page=2" });
  assert.deepEqual(protectedRouteState("ready", { id: 1 }, "/"), { kind: "allow" });
});

test("registration validates email, name, password length, and confirmation", () => {
  const valid = { mode: "register", fullName: "Alex Morgan", email: "alex@example.test", password: "long-synthetic-password", confirmation: "long-synthetic-password" };
  assert.equal(validateAuthForm(valid), "");
  assert.match(validateAuthForm({ ...valid, email: "bad" }), /valid email/);
  assert.match(validateAuthForm({ ...valid, fullName: " " }), /name/);
  assert.match(validateAuthForm({ ...valid, password: "short", confirmation: "short" }), /12 characters/);
  assert.match(validateAuthForm({ ...valid, confirmation: "different-password" }), /do not match/);
});

test("login does not require registration-only fields", () => {
  assert.equal(validateAuthForm({ mode: "login", email: "alex@example.test", password: "any-existing-password" }), "");
  assert.match(validateAuthForm({ mode: "login", email: "alex@example.test", password: "" }), /password/);
});
