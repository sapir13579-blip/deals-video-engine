# Deals video engine

Turns an approved product script into a vertical 9:16 video: real product photos with a slow zoom,
a Hebrew voice (Gemini TTS, one call per video), captions that start exactly with each spoken sentence,
and an "ad / affiliate links / AI" label. Runs hourly in GitHub Actions and reports back to the app.

- `render.py job.json out.mp4` renders one job locally; `render.py --queue` takes jobs from the app.
- `find_products.py "<search words>"` lists best-selling products from public search pages.
- Fonts: Rubik, SIL Open Font License 1.1 (https://openfontlicense.org).
