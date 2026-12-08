# Vendored front-end libraries

Downloaded once with curl on 2026-12-07 and served locally. The app makes no CDN requests at runtime.

| File | Version | URL |
|---|---|---|
| d3.min.js | d3 7.9.2 | https://cdn.jsdelivr.net/npm/d3@7/dist/d3.min.js |
| topojson-client.min.js | topojson-client 3.1.0 | https://cdn.jsdelivr.net/npm/topojson-client@3/dist/topojson-client.min.js |
| countries-110m.json | world-atlas 2.0.2 | https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json |

Country features in `countries-110m.json` carry a 3-digit numeric `id` (ISO 3166-1 numeric) that matches `iso_num` from `/api/countries`.
