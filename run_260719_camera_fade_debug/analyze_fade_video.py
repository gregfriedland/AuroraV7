#!/usr/bin/env python3
"""Measure horizontal and temporal artifacts in a camera recording of a panel."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np


class FadeVideoAnalyzer:
    def __init__(self, video: Path, output_dir: Path) -> None:
        self.video = video
        self.output_dir = output_dir
        self.source_corners = np.float32(
            ((100, 423), (850, 494), (950, 690), (100, 690))
        )
        self.panel_size = (512, 128)

    def run(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        capture = cv2.VideoCapture(str(self.video))
        if not capture.isOpened():
            raise RuntimeError(f"cannot open {self.video}")

        fps = capture.get(cv2.CAP_PROP_FPS)
        destination = np.float32(((0, 0), (511, 0), (511, 127), (0, 127)))
        transform = cv2.getPerspectiveTransform(self.source_corners, destination)
        metrics: list[tuple[float, float, float, float, float]] = []
        contact_frames: list[np.ndarray] = []
        worst_frames: dict[str, list[tuple[float, float, np.ndarray]]] = {
            "row_edge": [],
            "temporal_half_split": [],
        }
        previous_value: np.ndarray | None = None
        frame_index = 0

        while True:
            ok, frame = capture.read()
            if not ok:
                break
            panel = cv2.warpPerspective(frame, transform, self.panel_size)
            value = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)[:, :, 2].astype(np.float32)
            row_mean = value.mean(axis=1)
            row_smooth = np.convolve(row_mean, np.ones(5) / 5, mode="valid")
            split = abs(float(row_mean[:64].mean() - row_mean[64:].mean()))
            row_edge = float(np.abs(np.diff(row_smooth)).max())
            temporal_split = 0.0
            if previous_value is not None:
                delta = value - previous_value
                temporal_split = abs(
                    float(delta[:64].mean() - delta[64:].mean())
                )
            metrics.append(
                (
                    frame_index / fps,
                    float(value.mean()),
                    split,
                    row_edge,
                    temporal_split,
                )
            )
            for name, score in (
                ("row_edge", row_edge),
                ("temporal_half_split", temporal_split),
            ):
                candidates = worst_frames[name]
                candidates.append((score, frame_index / fps, panel.copy()))
                candidates.sort(key=lambda candidate: candidate[0], reverse=True)
                del candidates[5:]
            if frame_index % max(1, round(fps * 5)) == 0:
                contact_frames.append(panel)
            previous_value = value
            frame_index += 1

        capture.release()
        if not metrics:
            raise RuntimeError(f"no frames decoded from {self.video}")

        csv_path = self.output_dir / f"{self.video.stem}-metrics.csv"
        with csv_path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ("time_s", "mean_value", "half_split", "row_edge", "temporal_half_split")
            )
            writer.writerows(metrics)

        contact = np.hstack(contact_frames)
        cv2.imwrite(str(self.output_dir / f"{self.video.stem}-panel-contact.jpg"), contact)
        for name, candidates in worst_frames.items():
            labeled = []
            for score, timestamp, panel in candidates:
                cv2.putText(
                    panel,
                    f"t={timestamp:.3f}s {score:.2f}",
                    (8, 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )
                labeled.append(panel)
            cv2.imwrite(
                str(self.output_dir / f"{self.video.stem}-{name}-worst.jpg"),
                np.vstack(labeled),
            )

        values = np.asarray(metrics)
        active = values[:, 1] > 20
        print(f"video={self.video}")
        print(f"frames={len(metrics)} fps={fps:.3f}")
        for column, name in ((2, "half_split"), (3, "row_edge"), (4, "temporal_half_split")):
            samples = values[active, column]
            print(
                f"{name}: median={np.median(samples):.3f} "
                f"p99={np.percentile(samples, 99):.3f} max={samples.max():.3f}"
            )
            worst = np.argsort(values[:, column])[-5:][::-1]
            print("  worst_times_s=" + ",".join(f"{values[index, 0]:.3f}" for index in worst))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    arguments = parser.parse_args()
    FadeVideoAnalyzer(arguments.video, arguments.output_dir).run()
