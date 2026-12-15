"""
isolation_detector.py
=====================
Isolation Forest Machine Learning Anomaly Detector for IoT Microclimate Gateway.
Performs real-time edge anomaly detection on multi-sensor microclimate telemetry:
- Inputs: Ambient Temperature (deg C), Relative Humidity (%RH), Dew Point Spread (deg C).
- Outputs: is_anomaly (0: Normal, 1: Anomaly), anomaly_score (0.0 to 1.0).

Strictly English. Zero icons or emojis.
"""

import math
import threading
from collections import deque
from typing import List, Tuple

try:
    import numpy as np
    from sklearn.ensemble import IsolationForest
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False


class IsolationDetector:
    """
    Edge Machine Learning Anomaly Detector using Scikit-Learn Isolation Forest.
    Pre-trains an initial baseline to ensure immediate prediction capability,
    and dynamically adapts to normal sensor drift while rejecting anomalies.
    """

    TEMPERATURE_ALARM_THRESHOLD_C = 33.0
    TEMP_SAFE_BOUND = 31.5
    HUMIDITY_HIGH_THRESHOLD = 85.0
    HUMIDITY_SAFE_BOUND = 75.0
    DEW_SPREAD_DANGER_C = 2.5
    DEW_SPREAD_SAFE_C = 4.0

    def __init__(
        self,
        window_size: int = 200,
        retrain_interval: int = 50,
        contamination: float = 0.02,
        random_state: int = 42,
    ):
        self.window_size = window_size
        self.retrain_interval = retrain_interval
        self.contamination = contamination
        self.random_state = random_state
        self.lock = threading.Lock()
        self.buffer = deque(maxlen=window_size)
        self.samples_since_retrain = 0
        self.model = None
        self.smoothed_score = None
        self.current_is_anomaly = 0

        self._initialize_baseline_model()

    def _generate_synthetic_baseline(self, num_samples: int = 100) -> List[List[float]]:
        """Generate safe baseline samples representing normal microclimate conditions."""
        samples = []
        for i in range(num_samples):
            temp_val = 23.0 + float((i * 7) % 8)       # 23.0 - 30.0 C
            hum_val = 50.0 + float((i * 11) % 22)     # 50.0 - 71.0 %RH
            spread_val = max(4.5, (100.0 - hum_val) / 5.0 + (temp_val - 25.0) * 0.2)
            samples.append([temp_val, hum_val, spread_val])
        return samples

    def _initialize_baseline_model(self) -> None:
        """Fits initial model with baseline data to avoid cold-start delays."""
        baseline_samples = self._generate_synthetic_baseline(100)
        for s in baseline_samples:
            self.buffer.append(s)

        if HAS_SKLEARN:
            X = np.array(baseline_samples, dtype=float)
            self.model = IsolationForest(
                n_estimators=100,
                contamination=self.contamination,
                random_state=self.random_state,
            )
            self.model.fit(X)

    def _fit_model(self, data_list: List[List[float]]) -> None:
        """Trains an Isolation Forest model on the provided data snapshot."""
        if not HAS_SKLEARN or len(data_list) < 10:
            return
        X = np.array(data_list, dtype=float)
        stds = np.std(X, axis=0)
        if np.any(stds < 1e-2):
            noise = np.random.normal(0, [0.4, 1.0, 0.3], size=X.shape)
            X = X + noise

        model = IsolationForest(
            n_estimators=100,
            contamination=self.contamination,
            random_state=self.random_state,
        )
        model.fit(X)
        self.model = model

    def update_and_predict(
        self, temperature: float, humidity: float = 60.0, dew_spread: float = 6.0
    ) -> Tuple[int, float]:
        """
        Infers anomaly status and normalized anomaly score for microclimate readings.
        Returns:
            is_anomaly: 1 if anomaly detected, else 0
            anomaly_score: normalized float between 0.0 (safe) and 1.0 (extreme anomaly)
        """
        try:
            t = float(temperature)
            h = float(humidity)
            sp = float(dew_spread)
        except (ValueError, TypeError):
            return 1, 0.90

        if not all(math.isfinite(value) for value in (t, h, sp)):
            return 1, 0.90

        hard_anomaly = (
            t >= self.TEMPERATURE_ALARM_THRESHOLD_C
            or h >= self.HUMIDITY_HIGH_THRESHOLD
            or sp <= self.DEW_SPREAD_DANGER_C
        )

        sample = [t, h, sp]

        if not HAS_SKLEARN or self.model is None:
            is_anom = 1 if hard_anomaly else 0
            score = 0.95 if is_anom else 0.10
            return is_anom, score

        with self.lock:
            X_eval = np.array([sample], dtype=float)
            try:
                raw_df = float(self.model.decision_function(X_eval)[0])
                _ = int(self.model.predict(X_eval)[0])
            except Exception:
                return 1, 0.90

            ml_anomaly_prob = 1.0 / (1.0 + math.exp(raw_df * 8.0))
            is_safe_ambient = (
                t < self.TEMP_SAFE_BOUND
                and h < self.HUMIDITY_SAFE_BOUND
                and sp > self.DEW_SPREAD_SAFE_C
            )

            if hard_anomaly:
                raw_score = 0.95
            elif is_safe_ambient:
                temp_ratio = max(0.0, min(1.0, (t - 20.0) / (self.TEMP_SAFE_BOUND - 20.0)))
                raw_score = 0.05 + 0.15 * temp_ratio * ml_anomaly_prob
            else:
                temp_factor = max(0.0, (t - self.TEMP_SAFE_BOUND) / (self.TEMPERATURE_ALARM_THRESHOLD_C - self.TEMP_SAFE_BOUND))
                hum_factor = max(0.0, (h - self.HUMIDITY_SAFE_BOUND) / (self.HUMIDITY_HIGH_THRESHOLD - self.HUMIDITY_SAFE_BOUND))
                spread_factor = max(0.0, (self.DEW_SPREAD_SAFE_C - sp) / (self.DEW_SPREAD_SAFE_C - self.DEW_SPREAD_DANGER_C))
                elevated_factor = max(temp_factor, hum_factor, spread_factor)
                raw_score = 0.40 + 0.45 * max(elevated_factor, ml_anomaly_prob)

            if hard_anomaly:
                self.smoothed_score = max(self.smoothed_score or 0.0, 0.90)
            elif self.smoothed_score is None:
                self.smoothed_score = raw_score
            else:
                alpha = 0.35
                self.smoothed_score = alpha * raw_score + (1.0 - alpha) * self.smoothed_score

            anomaly_score = round(min(1.0, max(0.0, self.smoothed_score)), 2)

            if hard_anomaly or anomaly_score >= 0.60:
                self.current_is_anomaly = 1
                anomaly_score = max(anomaly_score, 0.65)
                if hard_anomaly:
                    anomaly_score = max(anomaly_score, 0.90)
            elif anomaly_score <= 0.40 and not hard_anomaly:
                self.current_is_anomaly = 0
            is_anomaly = self.current_is_anomaly

            if is_anomaly == 0 and is_safe_ambient:
                self.buffer.append(sample)
                self.samples_since_retrain += 1
                if self.samples_since_retrain >= self.retrain_interval:
                    self.samples_since_retrain = 0
                    self._fit_model(list(self.buffer))

        return is_anomaly, anomaly_score
