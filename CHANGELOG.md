# Changelog

## Unreleased

- Add planet-locked alignment for moving Solar System targets. The new "Lock onto" option in the Align tab defaults to Auto: when every input tracks the same target (JWST `TARGTYPE=MOVING`), frames are registered on its tracked position (`MT_AVRA`/`MT_AVDEC`) and the stars are left to drift. All other data still aligns on the sky. Works on saturated planets, because no disk pixels are needed.
- Keep one layer per visit for moving targets in Download -> Unzip -> WCS Align (`F070W_o002`, `F070W_o004`) instead of silently mixing epochs, which failed with "No common overlap found".
- Record the alignment frame in the FITS header (`ALNFRAME`, `ALNTARG`), job manifest and alignment log.
- Stop the windowed build from printing "Logging error" tracebacks when it has no console, and stop reporting align-only inputs as products outside the job folder.

## 3.2.7

- Fix the Import MAST CSV window opening empty: it failed while building its Products list, so no observation rows could be chosen. All CSV rows are listed and preselected again.
- Write every aligned filter (and every normalized alignment output) into one flat `final/output` folder instead of a separate subfolder per filter, so the whole aligned set can be imported in a single selection. Mosaic outputs keep their per-filter folders.

## 3.2.6

- Add full-field global visual normalization after relative detector matching: remove broad illumination gradients and remaining detector pedestals, and use a common zero sky level across bands.
- Detect compact and resolved sources at multiple scales, protect them while fitting clipped sky cells, and use a source-free median surface to follow background discontinuities.
- Apply automatically to normalized drafts before cosmetic hole filling and to the separate normalized high-resolution copy at full strength by default. Preserve the original science mosaic and do not apply multiplicative photometric gains.
- Bound analysis to 500,000 sampled pixels and stream corrections in small row blocks, with cancellation and atomic output replacement.
- Record global normalization method, source-mask fraction and sky target in FITS headers and job quality reports.
- Validate source contrast, unit scaling, coverage, masks, streamed FITS parity and cancellation; exercise the global model in the packaged-runtime smoke check.

## 3.2.5

- Automatically inspect completed Mosaic-tab science and draft outputs for internal holes, including single-pixel defects, before optional background cleanup.
- Scan every pixel in bounded strips and join components across strip boundaries; preserve genuinely uncovered exterior sky.
- Recover holes only from valid original data, with local background matching; respect source weight masks and update coverage/relative-weight maps after recovery.
- Save quality JSON reports and FITS audit metadata; show recovered and remaining pixel counts at completion.
- After source-backed auditing, optionally fill remaining enclosed draft gaps cosmetically (enabled by default), with a separate interpolation mask, FITS provenance, and unchanged measured coverage. Never interpolate science outputs.
- Reject known saturated native DECam samples using header thresholds, and match weight extensions by shape/EXTVER for virtual science inputs.
- Preselect repair sources using cached projected bounds and avoid decoding unrelated science HDUs during mask discovery.
- Verify automatic hole repair in the packaged runtime smoke check.

## 3.2.4

- Replace whole-tile median equalization with robust joint overlap normalization using spatial median cells, outlier rejection, sparse least squares, and regularized tile slopes.
- Use the same additive sky model for mean, median, feather, disk-backed mosaics, drafts, and seam repair; keep disconnected science tiles independent.
- Replace draft high-pass cleanup with optional source-masked per-detector sky fitting before blending, including a scalar fallback for sparse sky cells.
- Preserve finite-data masks, photometric gains, and the reference sky plane in overlap-only mode; record normalization in FITS headers.
- Invalidate previously combined resume caches when the normalization method changes.
- Bound sampling to 8 million float pixels across tiles and remove duplicate draft correction arrays and scratch copies.
- Exercise the new sparse solver in the packaged-runtime smoke check.

## 3.2.3

- Fetch SkyView FITS backgrounds through NASA's direct HTTPS interface, without importing astroquery's unrelated VO/SAMP dependencies; bound request size/time and cache recent cutouts.
- Keep area selection available on an offline celestial WCS grid when the sky service is unavailable.
- Add coverage-window output scale controls synchronized with the Mosaic tab, plus live per-filter width x height readouts for the full footprint or selected/rotated area.
- Compute dimensions with the same native geometry, scale overrides, and crop operations as the final mosaic writer, using headers rather than full science arrays.
- Composite transparent coverage fills once per filter so overlapping frames do not obscure the sky image.
- Deliver background worker results through a UI-thread queue and keep long status/file labels within the coverage window.

## 3.2.2

- Recognize optical ugrizY, common RGB/narrowband names, DECam descriptive FILTER headers, and compressed FITS filenames; retain custom filter header names.
- Use consistent header-first filter detection in mosaic grouping, multi-CCD inputs, coverage previews, and suggested names.
- Add Auto (safe RAM) worker selection, enabled by default, with persistent manual override.
- Bound concurrency using currently free RAM and leave two CPU threads plus at least 40% of available RAM outside the processing budget.
- Use spare CPU capacity for parallel blocks inside large tiles, within the same overall resource limits.
- Reproject in float32 blocks and blend feather mosaics with reusable workspaces instead of full tile/weight stacks.
- Avoid redundant coordinate roundtrips only for nearby, undistorted small TAN fields; retain checks for wide or distorted fields.
- Expand regression tests and validate numerical output against the previous mosaic path.

## 3.2.1

- Fix crashes when starting mosaics, cleaning backgrounds, or repairing seams after the UI refactor.
- Restore WCS coverage previews and filter navigation by retaining the window's selected filters.
- Fix filename extraction from MAST download URLs containing an encoded product URI.
- Fix mean-mosaic coverage and weight-map output by passing the coadd coverage array to the product writer.
- Validate the packaged FITS/reprojection smoke check before creating release archives.
- Add seven workflow regression tests, including Tk coverage-window construction and synthetic FITS processing.

The Windows installer retains the existing application ID and supports upgrading an existing installation.
