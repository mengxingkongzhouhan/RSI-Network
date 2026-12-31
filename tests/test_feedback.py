"""Feedback contains development measurements and recoverable proposal errors."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from network_rsi.core import save
from network_rsi.evolution.feedback import latest_feedback


class FeedbackTests(unittest.TestCase):
    def test_feedback_tracks_rejections_and_selected_metrics(self):
        with TemporaryDirectory() as td, patch.dict(os.environ, RSI_RUN=td):
            folder = Path(td) / "trials"
            self.assertEqual(latest_feedback(), "")
            save(
                folder / "0.json",
                dict(
                    candidate="seed",
                    metrics={"combined_score": 1.0},
                    observations=[dict(name="dev", measurements={"mean_fct": 10})],
                ),
            )
            save(folder / "1.json", dict(rejection="invalid port"))
            feedback = latest_feedback()
            self.assertIn("mean_fct", feedback)
            self.assertIn("invalid port", feedback)
