# Third-party notices

This integration adapts code and knowledge from the following project.

## psquare-mcp

- Project: https://github.com/thehesiod/psquare-mcp
- License: MIT (full text below)
- What was adapted:
  - `parse_notices()` in `custom_components/parentsquare/parsers.py` follows
    psquare-mcp's notices parser (`src/parentsquare_mcp/parsers/notices.py`):
    selecting `div.ps-box` cards by their `notice-type-alert` /
    `notice-type-document` class, reading the title from `span.notice-title`,
    stripping the `Alert:` / `Document:` prefix, and taking the date from the
    first non-separator `.feed-metadata` span that is not the `text-dark`
    school-name span.
  - `parse_feed_posts()` in the same file is a separate implementation, but it
    uses the same page selectors and approach as psquare-mcp's feed parser
    (`src/parentsquare_mcp/parsers/feeds.py`): `role="heading"` titles,
    `a.user-name` authors, `.time-ago` `data-timestamp` dates with a text
    fallback, and preferring the hidden `.expanded-text` description over the
    truncated one before stripping a trailing "Read More".
  - The ParentSquare page paths used in `custom_components/parentsquare/api.py`
    (`/schools/{id}/feeds`, `/schools/{id}/groups/{gid}/feeds` and
    `/schools/{id}/notices`) come from psquare-mcp's
    `src/parentsquare_mcp/config.py`.

```text
MIT License

Copyright (c) 2026 Alexander Mohr

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
