# Privacy Model

The API separates consent to process an image for a requested scan, consent to retain the image in personal history, and explicit opt-in consent to use anonymized data for research or model development. Research consent defaults to false and never follows automatically from application use.

The scan API requires `SCAN_PROCESSING` consent. `STORE_SCAN_IMAGES=false` is the default; retained files use randomized private storage keys and are not publicly served. Account deletion and export workflows remain future implementation work.
