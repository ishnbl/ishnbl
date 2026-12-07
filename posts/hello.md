---
title: Hello, and how this site renders math
date: 2026-07-26
description: A short test post exercising headings, code, math, quotes, and footnotes, so I can see how everything renders.
---

This post exists to check that every piece of the pipeline works. If it looks
right in both light and dark mode, the build is doing its job.

## Headings and prose

Body text is set in a system serif at 17–18px with generous leading, the same
as the front page. Sections get a heading, a bit of air above it, and nothing
else. The palette is monochrome, so weight and spacing do the separating rather
than colour.

### A third-level heading

Lists work as expected:

- one item
- another item, with `inline code` in it
- a third

## Code

Highlighting happens at build time with Pygments, so no JavaScript runs in your
browser. Fence the block and name the language:

```python
def logsumexp(xs: list[float]) -> float:
    """Numerically stable log-sum-exp."""
    m = max(xs)
    return m + math.log(sum(math.exp(x - m) for x in xs))
```

Shell blocks work too:

```bash
python3 build.py && open blog/index.html
```

## Math

Inline math sits in the run of text: the softmax temperature $\tau$ controls how
sharp the distribution is, and as $\tau \to 0$ the sample becomes the argmax.

Display math gets its own line:

$$
p_i = \frac{\exp(z_i / \tau)}{\sum_{j=1}^{n} \exp(z_j / \tau)}
$$

And something taller, to check vertical spacing:

$$
\mathrm{KL}(P \parallel Q) = \sum_{x \in \mathcal{X}} P(x) \log \frac{P(x)}{Q(x)}
$$

A literal dollar sign still works: it costs \$5, and `$PATH` in code is left
alone.

## Quotes

> All models are wrong, but some are useful.
>
> A second paragraph inside the same quote, to check spacing.

## Footnotes

Footnotes land at the bottom of the page with a link back to where you were.[^1]
You can have more than one.[^kl]

[^1]: This is the first footnote. It can hold a full sentence or two.
[^kl]: KL divergence is not symmetric, which is exactly why the direction you
    pick during distillation matters.
