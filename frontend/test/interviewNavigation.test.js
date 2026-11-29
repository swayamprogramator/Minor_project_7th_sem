import test from "node:test";
import assert from "node:assert/strict";
import { nextQuestionIndex, previousQuestionIndex } from "../src/interviewNavigation.js";

test("previous navigation returns from the final question to its predecessor", () => {
  assert.equal(previousQuestionIndex(4, 5), 3);
});

test("previous navigation stays at the first question", () => {
  assert.equal(previousQuestionIndex(0, 5), 0);
});

test("next navigation advances but stays within the primary question set", () => {
  assert.equal(nextQuestionIndex(3, 5), 4);
  assert.equal(nextQuestionIndex(4, 5), 4);
});
