"""Filesystem layout of one experiment archive."""

from pathlib import Path

from network_rsi.core.experiment import read, save


class RunArchive:
    """Write the stable, machine-readable files of one run directory."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def read(self, name):
        return read(self.root / name)

    def write(self, name, data):
        save(self.root / name, data)
        return data

    def save_settings(self, data):
        return self.write("settings.json", data)

    def save_experiment(self, data):
        return self.write("experiment.json", data)

    def save_manifest(self, manifest):
        return self.write("manifest.json", manifest)

    def save_reference(self, rows):
        return self.write("reference.json", rows)

    def save_observations(self, archive):
        return self.write("observations.json", archive)

    def save_scores(self, results):
        return self.write("scores.json", results)


__all__ = ["RunArchive"]
