# Where the built-in map outline comes from

`countries-110m.json` holds the outlines of 177 countries at a scale meant for whole-world and whole-continent views.

- The shapes come from [Natural Earth](https://www.naturalearthdata.com/), which is in the public domain.
- The file itself is copied unchanged from the npm package `world-atlas`, version 2.0.2, which packs Natural Earth's shapes as TopoJSON. That package is under the ISC licence, whose text is below.
- Borders follow Natural Earth's own choices for places where a border is disputed. When a piece needs a different border, give the map layer your own outline file with `"outline"`.

```
Copyright 2013-2019 Michael Bostock

Permission to use, copy, modify, and/or distribute this software for any purpose
with or without fee is hereby granted, provided that the above copyright notice
and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
THIS SOFTWARE.
```
