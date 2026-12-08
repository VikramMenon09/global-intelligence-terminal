# Third-party notices

Files copied into this repository under `web/vendor/` and `web/css/fonts/`. Name, version and copyright are taken from the file's own header (or, for the data file, from `web/vendor/README.md`). The publishers' license texts are bundled beside the files (`web/vendor/LICENSE-*.txt`, `web/css/fonts/OFL-*.txt`).

| File | Name and version | Header statement | License |
|---|---|---|---|
| `web/vendor/d3.min.js` | d3 7.9.2 | "Copyright 2010-2026 Mike Bostock" (https://d3js.org) | ISC, `web/vendor/LICENSE-d3.txt` |
| `web/vendor/topojson-client.min.js` | topojson-client 3.1.0 | "Copyright 2019 Mike Bostock" (https://github.com/topojson/topojson-client) | ISC, `web/vendor/LICENSE-topojson-client.txt` |
| `web/vendor/countries-110m.json` | world-atlas 2.0.2, `countries-110m.json` | no header; the file is plain JSON | ISC, `web/vendor/LICENSE-world-atlas.txt`; the boundaries come from Natural Earth |
| `web/css/fonts/source-serif-4-latin.woff2`, `web/css/fonts/source-serif-4-latin-ext.woff2` | Source Serif 4 (latin and latin-ext subsets), variable font, woff2 | no header; binary font files copied from the shared theme folder | SIL Open Font License 1.1, text in `web/css/fonts/OFL-*.txt` |
| `web/css/fonts/source-sans-3-latin.woff2`, `web/css/fonts/source-sans-3-latin-ext.woff2` | Source Sans 3 (latin and latin-ext subsets), variable font, woff2 | no header; binary font files copied from the shared theme folder | SIL Open Font License 1.1, text in `web/css/fonts/OFL-*.txt` |

No other third-party code, fonts or images are vendored. `web/css/theme.css` is first-party. Python dependencies are installed from `requirements.txt` and are not copied into the repository.
