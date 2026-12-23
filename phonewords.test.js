'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { findMatches } = require('./phonewords.js');

test('finds a word while preserving formatting and 0 and 1', () => {
  assert.ok(findMatches('+1 (800) 356-9377').includes('+1 (800) FLO-WERS'));
});

test('combines multiple words and ranks longer matches first', () => {
  const matches = findMatches('438-3663');
  assert.equal(matches[0], 'GET-FOOD');
  assert.ok(matches.indexOf('GET-FOOD') < matches.indexOf('438-FOOD'));
});

test('accepts custom words without case sensitivity and deduplicates results', () => {
  const matches = findMatches('1-226-3999', 'Acme, ACME');
  assert.ok(matches.includes('1-ACM-E999'));
  assert.equal(new Set(matches).size, matches.length);
});

test('returns no matches when nothing can be translated', () => {
  assert.deepEqual(findMatches('101-0101'), []);
});

test('rejects invalid numbers and limits results', () => {
  for (const number of ['', '12', '1234567890123456', '123 ext 456', '12+345']) {
    assert.throws(() => findMatches(number));
  }
  assert.ok(findMatches('227227227227227', 'bar car').length <= 100);
});
