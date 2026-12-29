import assert from 'node:assert/strict';
import { test } from 'node:test';
import { cutAnswer } from '../src/highlight.js';

const point = (words, verdict = 'full') => ({ words, verdict });
const show = (answer, ...points) => cutAnswer(answer, points).map((p) => `${p.text}${p.points.length ? `[${p.points}]` : ''}`);

test('marks the words of a point', () => {
  assert.deepEqual(show('only one server does it', point('one server')), ['only ', 'one server[0]', ' does it']);
});

test('points can share words', () => {
  assert.deepEqual(show('abcdef', point('abcd'), point('cdef')), ['ab[0]', 'cd[0,1]', 'ef[1]']);
});

test('nothing is lost', () => {
  const answer = 'The lease ends, so another server can take it.';
  for (const words of ['The lease', 'take it.', answer, 'not in there', '']) {
    assert.equal(cutAnswer(answer, [point(words), point('ends')]).map((p) => p.text).join(''), answer);
  }
});

test('missing points mark nothing', () => {
  assert.deepEqual(show('some answer', point('some', 'missing')), ['some answer']);
  assert.deepEqual(show(''), []);
});
