# Sample strips

Put four real photos here with exactly these names (or edit `manifest.json`):

| File | What to photograph |
|---|---|
| `01-dolo-650.jpg` | Dolo 650, back of the strip, composition and EXP visible |
| `02-combiflam.jpg` | Combiflam, composition (Ibuprofen + Paracetamol) visible |
| `03-crocin-650.jpg` | Crocin 650 (not in the dataset, so it is read from the printed label) |
| `04-expired.jpg` | Any strip whose EXP date has passed |

Tips: flat surface, daylight, no flash (foil glare hides text), fill the frame.
The "Try sample strips" button sends these photos through the real pipeline
(S3, Textract, engine, Polly), exactly like a camera photo. Nothing is precomputed.

Also run `python scripts/capture_case.py web/samples/01-dolo-650.jpg` for each one,
fill in the expected values, and keep the cases as regression tests.
