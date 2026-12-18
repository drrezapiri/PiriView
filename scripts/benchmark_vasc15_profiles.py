"""Reproducible synthetic CTA benchmark; no patient data or rendered-width estimates."""

import argparse
import cProfile
import json
import pstats
import sys
from math import isfinite
from pathlib import Path
from threading import Event
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from profile_phantoms import clinical_phantom

from piriview.vascular.cpr import parameterize_path
from piriview.vascular.segmentation_geometry import calculate_profile, profile_section


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--length", type=float, default=239.0)
    parser.add_argument("--straight", action="store_true")
    parser.add_argument("--radius", type=float, default=6.3)
    parser.add_argument("--reference-stations", type=int, default=0)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    binding, path = clinical_phantom(
        args.length, straight=args.straight, radius_mm=args.radius
    )
    request = (path, ("benchmark",))
    stats = cProfile.Profile()
    if args.profile:
        stats.enable()
    timings = []
    for _ in range(max(1, args.repeat)):
        started = perf_counter()
        try:
            if args.compare:
                from piriview.segmentation.section_area import SectionAreaSampler

                geometry = parameterize_path(path)
                sampler = SectionAreaSampler(binding.mask.values, 1, binding.affine)
                comparisons = []
                for fraction in (0.0, 0.28, 0.47, 0.63, 1.0):
                    station = geometry.length_mm * fraction
                    center, _, row, column = geometry.at(station)
                    actual = sampler.area(center, row, column, 16.0).area
                    reference = profile_section(
                        binding, center, row, column, Event(), lambda: None
                    ).area
                    comparisons.append(
                        {
                            "distance_mm": station,
                            "actual_mm2": actual,
                            "reference_mm2": reference,
                            "difference_mm2": actual - reference,
                        }
                    )
                report = {"comparisons": comparisons}
            elif args.reference_stations:
                geometry = parameterize_path(path)
                areas = []
                for s in geometry.arc_mm[: args.reference_stations]:
                    center, _, row, column = geometry.at(float(s))
                    areas.append(
                        profile_section(
                            binding, center, row, column, Event(), lambda: None
                        ).area
                    )
                report = {
                    "calculated": len(areas),
                    "area_range": [min(areas), max(areas)],
                }
            else:
                result = calculate_profile(binding, request, Event())
                report = {
                    "stations": len(result.distance_mm),
                    "valid": sum(isfinite(x) for x in result.area_mm2),
                    "processed": getattr(
                        result, "processed_count", len(result.distance_mm)
                    ),
                    "status": getattr(result, "stop_reason", ""),
                }
        except ValueError as error:
            report = {"error": str(error)}
        timings.append(perf_counter() - started)
    stats.disable()
    report.update(
        seconds=timings,
        length_mm=args.length,
        straight=args.straight,
        radius_mm=args.radius,
        shape=binding.mask.values.shape,
        spacing_mm=(0.45, 0.55, 0.65),
    )
    print(json.dumps(report), flush=True)
    if args.profile:
        pstats.Stats(stats).sort_stats("cumtime").print_stats(18)


if __name__ == "__main__":
    main()
