"""Planet-locked alignment: the target stays put, the stars are free to move."""

from __future__ import annotations

import logging
import queue

import numpy as np
import pytest
from astropy.io import fits
from astropy.wcs import WCS

from tsdp2 import logging_config
from tsdp2.astronomy import moving_target as mt
from tsdp2.astronomy.alignment import align_crop_many, wcs_alignment_check_paths
from tsdp2.astronomy.mosaicking import pick_reference_from_mosaic_paths
from tsdp2.downloads.pipeline import PipelineRunner
from tsdp2.output_paths import JobPaths

STAR_SKY = (356.1015, -4.2722)


def _gaussian(shape, x, y, sigma):
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    return np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma ** 2))


def _centroid(data, x, y, half=6):
    x0, y0 = int(round(x)) - half, int(round(y)) - half
    cut = np.nan_to_num(data[y0:y0 + 2 * half + 1, x0:x0 + 2 * half + 1])
    yy, xx = np.mgrid[:cut.shape[0], :cut.shape[1]]
    return (cut * xx).sum() / cut.sum() + x0, (cut * yy).sum() / cut.sum() + y0


@pytest.fixture
def planet_factory(tmp_path):
    """JWST-like frame: planet at the tracked position, optional fixed star."""
    def create(name, band, visit, ra, dec, *, scale=0.06, roll=0.0,
               shape=(160, 160), tracked=True, star=None, target="SATURN"):
        wcs = WCS(naxis=2)
        wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
        wcs.wcs.crpix = [shape[1] / 2 + 3.3, shape[0] / 2 - 2.7]
        # CRVAL is deliberately not the target, exactly like real products.
        wcs.wcs.crval = [ra - 0.6 / 3600, dec - 0.4 / 3600]
        wcs.wcs.cdelt = [-scale / 3600, scale / 3600]
        c, s = np.cos(np.radians(roll)), np.sin(np.radians(roll))
        wcs.wcs.pc = [[c, -s], [s, c]]
        px, py = (float(v) for v in wcs.wcs_world2pix(ra, dec, 0))
        data = 100 * _gaussian(shape, px, py, 0.15 / scale)
        if star is not None:
            sx, sy = (float(v) for v in wcs.wcs_world2pix(*star, 0))
            data = data + 100 * _gaussian(shape, sx, sy, 0.12 / scale)
        header = wcs.to_header()
        header["EXTNAME"] = "SCI"
        primary = fits.PrimaryHDU()
        primary.header.update(FILTER=band, OBSERVTN=visit)
        if tracked:
            primary.header.update(TARGTYPE="MOVING", TARGNAME=target)
            # MT_RA is only the first exposure; using it would misalign.
            header.update(MT_RA=ra + 2.2 / 3600, MT_DEC=dec,
                          MT_AVRA=ra, MT_AVDEC=dec)
        path = tmp_path / name
        fits.HDUList([
            primary, fits.ImageHDU(data.astype(np.float32), header=header),
            fits.ImageHDU(np.ones(shape, dtype=np.float32), name="WHT"),
        ]).writeto(path)
        return str(path)

    return create


def _align(tmp_path, reference, items, **kwargs):
    paths = JobPaths.create(tmp_path / "outputs", "planet")
    _folder, saved, log_path = align_crop_many(
        reference, "ref", items, paths, False, "median", False, **kwargs)
    products = {}
    for name, path, _coverage in saved:
        with fits.open(path) as hdul:
            products[name] = (hdul[0].data.copy(), hdul[0].header.copy())
    return products, open(log_path, encoding="utf-8").read()


def test_visits_24_days_apart_align_on_the_planet(tmp_path, planet_factory):
    reference = planet_factory("a.fits", "F070W", "002", 356.1009, -4.2728)
    moved = planet_factory("b.fits", "F356W", "004", 356.4761, -4.0141,
                           scale=0.09, roll=8.0, shape=(130, 128))
    items = [{"path": moved, "name": "moved"}]

    with pytest.raises(RuntimeError, match="No common overlap.*moving target"):
        _align(tmp_path, reference, items, align_frame=mt.ALIGN_FRAME_SKY)

    products, log = _align(tmp_path, reference, items)
    ref_data, header = products["ref"]
    x, y = (float(v) for v in WCS(header).wcs_world2pix(356.1009, -4.2728, 0))
    np.testing.assert_allclose(_centroid(ref_data, x, y), (x, y), atol=0.05)
    np.testing.assert_allclose(
        _centroid(products["moved"][0], x, y), (x, y), atol=0.05)
    assert header["ALNFRAME"] == "TARGET"
    assert header["ALNTARG"] == "SATURN"
    assert "Target lock moved: SATURN moved" in log


def test_selected_frame_decides_whether_planet_or_star_stays_fixed(
        tmp_path, planet_factory):
    reference = planet_factory(
        "a.fits", "F070W", "002", 356.1009, -4.2728, star=STAR_SKY)
    later = planet_factory(
        "b.fits", "F115W", "002", 356.1009 - 0.72 / 3600, -4.2728 + 0.42 / 3600,
        star=STAR_SKY)
    items = [{"path": later, "name": "later"}]

    def positions(products):
        data, header = products
        wcs = WCS(header)
        return [
            np.array(_centroid(data, *(float(v) for v in wcs.wcs_world2pix(*sky, 0)),
                               half=16 if sky is STAR_SKY else 8))
            for sky in ((356.1009, -4.2728), STAR_SKY)
        ]

    target, _log = _align(tmp_path, reference, items)
    planet_ref, star_ref = positions(target["ref"])
    planet, star = positions(target["later"])
    assert np.hypot(*(planet - planet_ref)) < 0.1
    assert np.hypot(*(star - star_ref)) > 5

    sky, _log = _align(tmp_path, reference, items,
                       align_frame=mt.ALIGN_FRAME_SKY)
    _planet_ref, star_ref = positions(sky["ref"])
    _planet, star = positions(sky["later"])
    assert np.hypot(*(star - star_ref)) < 0.1
    assert sky["ref"][1]["ALNFRAME"] == "SKY"


def test_auto_leaves_ordinary_and_mixed_inputs_on_the_sky(planet_factory):
    tracked = planet_factory("a.fits", "F070W", "002", 356.1, -4.27)
    fixed = planet_factory("b.fits", "F115W", "002", 356.1, -4.27, tracked=False)
    other = planet_factory("c.fits", "F115W", "002", 356.1, -4.27, target="TITAN")
    for path in (fixed, other):
        items = [{"path": path, "name": "x"}]
        assert mt.resolve_target_tracks(tracked, items)[0] is None
        with pytest.raises(RuntimeError):
            mt.resolve_target_tracks(tracked, items, mt.ALIGN_FRAME_TARGET)


def test_lock_handles_right_ascension_wrap(planet_factory):
    path = planet_factory("a.fits", "F070W", "001", 0.0002, 1.0)
    header = fits.getheader(path, 1)
    shifted, offset = mt.lock_header_to_track(
        header, mt.read_target_track(path), mt.TargetTrack("SATURN", 359.9998, 1.0))
    x, y = WCS(header).wcs_world2pix(0.0002, 1.0, 0)
    ra, dec = WCS(shifted).wcs_pix2world(x, y, 0)
    np.testing.assert_allclose([float(ra) % 360, float(dec)], [359.9998, 1.0],
                               atol=1e-8)
    assert offset == pytest.approx(1.44, abs=0.01)


def test_wcs_precheck_uses_the_same_frame(planet_factory):
    reference = planet_factory("a.fits", "F070W", "002", 356.1009, -4.2728)
    later = planet_factory("b.fits", "F115W", "002", 356.1007, -4.2727)
    items = [{"path": later, "name": "later"}]
    assert wcs_alignment_check_paths(reference, items)[0]["same"]
    assert not wcs_alignment_check_paths(
        reference, items, align_frame=mt.ALIGN_FRAME_SKY)[0]["same"]


def test_pipeline_keeps_every_visit_and_leaves_manifest_clean(
        tmp_path, planet_factory, caplog):
    for visit, ra, dec in (("002", 356.1009, -4.2728), ("004", 356.4761, -4.0141)):
        for band in ("F070W", "F356W"):
            planet_factory(f"o{visit}_{band.lower()}_i2d.fits", band, visit, ra, dec)
    messages = queue.Queue()
    runner = PipelineRunner(
        str(tmp_path), str(tmp_path), "align", "median", messages,
        job_paths=JobPaths.create(tmp_path / "work", "job"))
    logging.getLogger("tsdp").addHandler(caplog.handler)
    try:
        runner.run()
    finally:
        logging.getLogger("tsdp").removeHandler(caplog.handler)

    sent = list(messages.queue)
    layers = sent[-1]["mosaic_paths"]
    assert sent[-1]["result_kind"] == "align_ready"
    assert set(layers) == {
        "F070W_o002", "F070W_o004", "F356W_o002", "F356W_o004"}
    assert pick_reference_from_mosaic_paths(layers)[0] == "F070W_o002"
    assert "outside its job" not in caplog.text
    assert runner.manifest.products["final"] == []


def test_single_visit_keeps_plain_filter_names(planet_factory):
    groups = {"F070W": [planet_factory("a.fits", "F070W", "002", 356.1, -4.27)]}
    assert mt.split_moving_target_visits(groups) == groups


def test_windowed_build_without_stderr_logs_only_to_file(tmp_path, monkeypatch):
    monkeypatch.setattr(logging_config, "_LOG_NAME", "tsdp-windowed-test")
    monkeypatch.setattr("sys.stderr", None)
    logger = logging_config.configure_logging(tmp_path)
    logger.warning("still recorded")
    for handler in list(logger.handlers):
        assert isinstance(handler, logging.FileHandler)
        handler.close()
        logger.removeHandler(handler)
    assert "still recorded" in (tmp_path / "tsdp.log").read_text(encoding="utf-8")
