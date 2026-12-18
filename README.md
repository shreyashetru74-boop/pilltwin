# PillTwin

Finds your medicine's hidden twin.

Photograph every medicine strip on the table. PillTwin tells you, out loud in Hindi,
when two different brands contain the same medicine (Dolo 650 and Combiflam both contain
paracetamol) and when a strip has expired.

Built for Winter Hacks (WeMakeDevs × AWS Builder Center), Dec 17–20, 2026.

## Why

Older patients often see more than one doctor and buy medicines from more than one chemist.
The same active ingredient is sold under hundreds of brand names, so two strips that look
completely different can be the same medicine. The printed text is small, in English, and
easy to miss.

## What it never does

It reads what is printed on the strip and compares strips with each other. It never tells
anyone how much to take or when. Every spoken sentence comes from a fixed template, and a
guard rejects any dosing-style text (`src/dawai_engine/messages.py`).

## How it works

```
Phone camera ──► S3 (presigned PUT, deleted after 1 day)
                  │
API Gateway ──► Lambda /scan ──► Textract (read the strip)
                  │             └► matching engine (pure Python, tested offline)
                  │                  1. printed composition, every name checked against 1,809 known ingredients
                  │                  2. brand name, fuzzy-matched against ~247k Indian brands
                  │                  3. cross-strip checks: same ingredient, expired, expiring soon
                  ├► DynamoDB (OCR lines per cabinet, deleted after 1 day)
                  └► Polly, Kajal neural voice, Hindi ──► audio back to the phone
```

Engineering decisions worth knowing:

* **The printed label wins over the database.** The dataset lists at most two ingredients
  per medicine and misses some brands (Crocin 650 is not in it), so the composition printed
  on the strip is the primary source and the brand lookup is the fallback.
* **A brand match that contradicts the label is dropped**, not shown.
* **Numbers must agree.** "Calpol 500" can never match "Calpol 650".
* **Generic names are not brands.** "Paracetamol Tablets IP 650 mg" cannot pose as a brand.
* **Weak reads never raise a hard alarm.** A low-confidence match can only produce
  "possibly the same medicine, please confirm with a pharmacist".
* **Two strips of the same brand are stock, not a clash.**
* **Expiry is the end of the printed month, in Indian time**, and only text after
  EXP / USE BEFORE counts, so the manufacturing date is never read as expiry.
* **In-memory fuzzy index instead of DynamoDB**: fuzzy matching has to scan candidates; ~247k
  short names fit in Lambda memory and first-letter buckets keep each lookup to ~10k comparisons.

## What judges can see on the page

* **Boxes on the photo.** Textract's bounding boxes for the brand, each ingredient and the expiry date are drawn
  over the strip: red when that line is part of a warning, green when it is fine, with a numbered key below.
* **Try sample winter cold & flu strips.** Four real strip photos in `web/samples/` are sent through the
  same pipeline as a camera photo (S3, Textract, engine, Polly). Nothing is precomputed.
* **A safety badge.** The app never gives dosage advice; every spoken sentence is a fixed template checked by `assert_safe`.

## Run the tests (no AWS account needed)

```
pip install rapidfuzz pytest boto3
python -m pytest
```

## Deploy

```
sam build --use-container
sam deploy --guided          # region: us-east-1
```

Then upload the pronunciation lexicon (once per region, a few minutes before recording):

```
python scripts/put_lexicon.py --compare      # writes with.mp3 / without.mp3 so you can hear the difference
```

Put the `ApiUrl` output into `web/index.html`, add the four sample photos to `web/samples/`,
then host `web/` on AWS Amplify (manual deploy).

## Turning a misread photo into a test

```
python scripts/capture_case.py photos/strip.jpg   # saves Textract's lines to tests/cases/strip.json
# fill in "expect" with what the strip really says, run pytest, watch it fail, then fix the rules
```

Rebuild the medicine index from the source CSV:

```
python scripts/build_db.py indian_medicine_data.csv src/medicines.jsonl.gz
```

## AWS services

Amazon Textract (text and bounding boxes), Amazon Polly (Kajal, hi-IN neural, custom PLS lexicon), AWS Lambda, Amazon API Gateway (HTTP API),
Amazon S3, Amazon DynamoDB, AWS SAM CLI, AWS Amplify Hosting.

## AI coding tools used

Claude (Anthropic) helped write code and tests. Listed as the rules require.

## Credits

Medicine data: Indian Medicine Dataset by JuniorAlive (MIT). Fuzzy matching: RapidFuzz (MIT).
See `THIRD_PARTY_NOTICES.md`.
