/**
 * Cuts an answer into pieces, so that the words that earned a point can be marked.
 * Points can use the same words, so a piece knows all the points it belongs to.
 *
 * @returns [{ text, points: [index, ...] }]
 */
export const cutAnswer = (answer, points) => {
  const ranges = points.flatMap(({ words, verdict }, index) => {
    const from = words && verdict !== 'missing' ? answer.indexOf(words) : -1;
    return from < 0 ? [] : [{ from, to: from + words.length, index }];
  });
  const edges = [...new Set([0, answer.length, ...ranges.flatMap((r) => [r.from, r.to])])].sort((a, b) => a - b);
  return edges.slice(1).map((to, i) => ({
    text: answer.slice(edges[i], to),
    points: ranges.filter((r) => r.from < to && r.to > edges[i]).map((r) => r.index),
  }));
};
