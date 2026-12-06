# Test assets

`DejaVuSans.ttf` is used only by the golden tests to pin text metrics across
platforms. It is redistributed under the DejaVu Fonts license; see
`LICENSE_DEJAVU.txt`.

The production package does not bundle fonts. At runtime it uses `DDIAG_FONT`
or a system font, and falls back to heuristic widths with `W_FONT_MISSING`.
