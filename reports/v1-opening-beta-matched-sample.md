# Beta adjustment on matched opening samples

Register before fitting. Use exactly the beta-adjusted model's
training and test eligibility, including the prior-close warm-up
and gap handling. Fit the original raw ten features on those
same training rows and compare the resulting decisions against
the adjusted fit. All execution and fitted-model settings are
otherwise identical. This diagnoses the absence of entries in
the beta-adjusted screen. No later or holdout observations.

## Results

The raw and beta-adjusted fits used 475 training rows and exactly
the same 308 exploration and 62 validation dates. Both selected
zero trades. The original 495-row fit retained all eight exploration
signals and its sole validation signal when restricted to those
same scored dates.

The evaluation warm-up alone removed none of the original positive
signals. Refitting on the smaller training sample was sufficient to
remove all positive signals even without beta adjustment. This
points to training-window sensitivity. Reproduce with
`uv run --no-sync python data/v1-opening-beta-adjusted-model/matched.py`.
