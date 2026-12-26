"""Alignment on a moving Solar System target instead of the background sky.

JWST Level 3 products of a moving target are already stacked in the target's
frame, and every file records where the target was: ``MT_AVRA``/``MT_AVDEC``.
Between filters or visits the target moves against the stars, so an ordinary
WCS match registers the background and lets the planet slide (or finds no
overlap at all). Shifting each frame's WCS so its tracked position lands on the
reference frame's tracked position registers the planet instead.

The tracked position is used rather than a brightness centroid because planets
are routinely saturated: the disk is then a hole with no usable pixels.
"""

from __future__ import annotations

from tsdp2._deps import *
from tsdp2.logging_config import LOGGER
from tsdp2.astronomy.fits_io import _iter_requested_image_hdus, _parse_mosaic_hdu_ref

ALIGN_FRAME_AUTO = "Auto"
ALIGN_FRAME_SKY = "Stars (sky)"
ALIGN_FRAME_TARGET = "Moving target (planet)"
ALIGN_FRAMES = (ALIGN_FRAME_AUTO, ALIGN_FRAME_SKY, ALIGN_FRAME_TARGET)

# Mean position over the stacked exposures. MT_RA/MT_DEC is only the first
# exposure and is already arcseconds off for a fast target, so it is not used.
_TRACK_KEYS = ("MT_AVRA", "MT_AVDEC")


@dataclass(frozen=True)
class TargetTrack:
    """Tracked sky position of a moving target in one FITS product."""

    name: str
    ra: float
    dec: float
    visit: str = ""
    date: str = ""


def normalise_align_frame(value) -> str:
    """Return a known alignment frame, falling back to Auto."""
    text = str(value or "").strip()
    return text if text in ALIGN_FRAMES else ALIGN_FRAME_AUTO


def track_from_headers(*headers) -> Optional[TargetTrack]:
    """Build a track from FITS headers, or None when this is not one."""
    def first(key):
        for header in headers:
            value = header.get(key)
            if value not in (None, ""):
                return value
        return None

    if str(first("TARGTYPE") or "").strip().upper() != "MOVING":
        return None
    try:
        ra, dec = (float(first(key)) for key in _TRACK_KEYS)
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(ra) and np.isfinite(dec) and abs(dec) <= 90.0):
        return None
    name = str(first("TARGNAME") or first("TARGPROP") or "").strip().upper()
    return TargetTrack(
        name=name, ra=ra % 360.0, dec=dec,
        visit=str(first("OBSERVTN") or "").strip(),
        date=str(first("DATE-BEG") or first("DATE-OBS") or "").strip())


def read_target_track(path) -> Optional[TargetTrack]:
    """Read the moving-target track of a FITS file without loading pixels."""
    try:
        real_path, requested_hdu, _label = _parse_mosaic_hdu_ref(path)
        with fits.open(real_path, memmap=True, lazy_load_hdus=True) as hdul:
            primary = hdul[0].header
            for hdu in _iter_requested_image_hdus(hdul, requested_hdu):
                if hdu.header.get("NAXIS", 0) >= 2:
                    return track_from_headers(hdu.header, primary)
    except EXPECTED_OPERATION_ERRORS:
        LOGGER.debug("Could not read moving-target track", exc_info=True)
    return None


def resolve_target_tracks(reference_path, items, frame=ALIGN_FRAME_AUTO):
    """Return ``(reference_track, [track, ...], note)`` for an alignment run.

    ``reference_track`` is None when the run should align on the sky. Auto only
    locks onto the target when every input tracks the same one, so ordinary
    data behaves exactly as before.
    """
    frame = normalise_align_frame(frame)
    if frame == ALIGN_FRAME_SKY:
        return None, [], "Alignment frame: sky (selected)"

    ref_track = read_target_track(reference_path)
    tracks = [read_target_track(item["path"]) for item in items]
    missing = [
        os.path.basename(os.fspath(path))
        for path, track in zip(
            [reference_path] + [item["path"] for item in items],
            [ref_track] + tracks)
        if track is None
    ]
    names = {track.name for track in [ref_track] + tracks if track is not None}

    if frame == ALIGN_FRAME_TARGET:
        if missing:
            raise RuntimeError(
                "Moving-target alignment needs the tracked position "
                "(TARGTYPE=MOVING with MT_AVRA/MT_AVDEC) in every file. "
                f"Missing in: {', '.join(missing[:5])}"
                f"{' ...' if len(missing) > 5 else ''}")
        if len(names) > 1:
            raise RuntimeError(
                "Moving-target alignment needs one target, but these files "
                f"track: {', '.join(sorted(names))}")
    elif missing or len(names) != 1:
        return None, [], "Alignment frame: sky"

    return ref_track, tracks, (
        f"Alignment frame: moving target {ref_track.name or 'unnamed'}")


def lock_header_to_track(header, track: TargetTrack, ref_track: TargetTrack):
    """Return ``(shifted_header, offset_arcsec)`` with *track* on *ref_track*.

    Only CRVAL changes, so pixel scale and roll angle are preserved and north
    stays north. Iterated because the target is not exactly at CRPIX.
    """
    shifted = header.copy()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wcs = WCS(header, naxis=2)
        if not wcs.has_celestial:
            raise RuntimeError("Moving-target alignment needs a celestial WCS.")
        x, y = wcs.all_world2pix([track.ra], [track.dec], 0)
        lon, lat = wcs.wcs.lng, wcs.wcs.lat
        crval = np.array(wcs.wcs.crval, dtype=float)
        for _attempt in range(6):
            wcs.wcs.crval = crval
            wcs.wcs.set()
            world = wcs.all_pix2world(x, y, 0)
            d_lon = (ref_track.ra - float(world[lon][0]) + 180.0) % 360.0 - 180.0
            d_lat = ref_track.dec - float(world[lat][0])
            crval[lon] = (crval[lon] + d_lon) % 360.0
            crval[lat] += d_lat
            if max(abs(d_lon), abs(d_lat)) * 3600.0 < 1e-6:
                break
    shifted[f"CRVAL{lon + 1}"] = float(crval[lon])
    shifted[f"CRVAL{lat + 1}"] = float(crval[lat])

    d_ra = (ref_track.ra - track.ra + 180.0) % 360.0 - 180.0
    offset = np.hypot(
        d_ra * np.cos(np.radians(ref_track.dec)), ref_track.dec - track.dec)
    return shifted, float(offset * 3600.0)


def split_moving_target_visits(groups):
    """Split filter groups of one moving target into one group per visit.

    ``{"F200W": [o002, o004]}`` becomes ``{"F200W_o002": ..., "F200W_o004":
    ...}``. Picking a single file per filter would silently mix epochs in which
    the target sits on different sky. Anything that is not a multi-visit
    moving target is returned unchanged.
    """
    tracks = {
        path: read_target_track(path)
        for paths in groups.values() for path in paths
    }
    if not tracks or any(
            track is None or not track.visit for track in tracks.values()):
        return groups
    if len({track.visit for track in tracks.values()}) < 2:
        return groups
    split = {}
    for code, paths in groups.items():
        for path in paths:
            split.setdefault(f"{code}_o{tracks[path].visit}", []).append(path)
    return split


__all__ = [name for name in globals() if not name.startswith('__')]
