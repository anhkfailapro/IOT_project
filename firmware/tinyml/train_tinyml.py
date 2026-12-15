#!/usr/bin/env python3
"""
train_tinyml.py
===============
HCMUT IoT (CO3054) - Tiêu chí T05:
Công cụ thu thập/tổng hợp dữ liệu vi khí hậu, huấn luyện và export ra model TinyML cho ESP32-S3.

Quy trình:
1. Tổng hợp dữ liệu đặc trưng từ DHT20 & công thức điểm sương (temp, humidity, dew_point, dew_spread).
2. Huấn luyện mô hình Logistic Regression có chuẩn hóa z-score.
3. Đánh giá độ chính xác (Accuracy, Confusion Matrix, Classification Report).
4. Tự động xuất model sang header C thuần túy (tinyml_microclimate_model.h) phục vụ suy luận trên ESP32-S3 (T04).
"""

import math
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import train_test_split

# Output paths
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
HEADER_OUTPUT_PATH = PROJECT_ROOT / "include" / "tinyml_microclimate_model.h"


def calc_dew_point_c(temp_c: np.ndarray, rh: np.ndarray) -> np.ndarray:
    """Tính điểm sương (Dew Point, °C) theo công thức Magnus-Tetens."""
    a, b = 17.625, 243.04
    rh_clipped = np.clip(rh, 1.0, 100.0)
    alpha = np.log(rh_clipped / 100.0) + (a * temp_c) / (b + temp_c)
    return (b * alpha) / (a - alpha)


def generate_synthetic_dataset(num_samples: int = 2500, random_state: int = 42) -> tuple:
    """
    Sinh tập dữ liệu vi khí hậu cho tủ thiết bị / khu vực lưu trữ (DHT20):
    Features:
      0: temperature (°C)
      1: humidity (%RH)
      2: dew_point (°C)
      3: dew_spread = temperature - dew_point (°C) -> càng nhỏ càng dễ ngưng tụ sương
    Label:
      0: Normal / Safe (Vi khí hậu ổn định, an toàn)
      1: Condensation / Microclimate Hazard (Nguy cơ ngưng tụ sương cao hoặc ẩm/nhiệt bất thường)
    """
    rng = np.random.default_rng(random_state)

    n_safe = int(num_samples * 0.65)
    n_hazard = num_samples - n_safe

    # 1. Trạng thái bình thường: nhiệt độ ôn hòa, độ ẩm vừa phải, khoảng cách tới điểm sương đủ an toàn
    temp_safe = np.clip(rng.normal(loc=27.0, scale=2.5, size=n_safe), 20.0, 34.0)
    hum_safe = np.clip(rng.normal(loc=58.0, scale=7.0, size=n_safe), 35.0, 75.0)
    td_safe = calc_dew_point_c(temp_safe, hum_safe)
    spread_safe = temp_safe - td_safe

    X_safe = np.column_stack([temp_safe, hum_safe, td_safe, spread_safe])
    y_safe = np.zeros(n_safe, dtype=int)

    # 2. Trạng thái nguy cơ: độ ẩm cao sát điểm sương (dễ đọng sương) hoặc nhiệt độ/ẩm biến động bất thường
    n_cond = int(n_hazard * 0.6)
    n_other = n_hazard - n_cond

    # Kịch bản A: Độ ẩm cao, nhiệt độ gần điểm sương (dew_spread nhỏ < 2.5°C)
    temp_a = rng.uniform(20.0, 32.0, size=n_cond)
    hum_a = rng.uniform(82.0, 98.0, size=n_cond)
    td_a = calc_dew_point_c(temp_a, hum_a)
    spread_a = temp_a - td_a

    # Kịch bản B: Nhiệt độ cao hoặc độ ẩm tăng vọt bất thường
    temp_b = rng.uniform(33.0, 45.0, size=n_other)
    hum_b = rng.uniform(75.0, 96.0, size=n_other)
    td_b = calc_dew_point_c(temp_b, hum_b)
    spread_b = temp_b - td_b

    X_hazard = np.vstack([
        np.column_stack([temp_a, hum_a, td_a, spread_a]),
        np.column_stack([temp_b, hum_b, td_b, spread_b]),
    ])
    y_hazard = np.ones(n_hazard, dtype=int)

    X = np.vstack([X_safe, X_hazard]).astype(np.float32)
    y = np.concatenate([y_safe, y_hazard])

    # Gán nhãn thực tế theo ngưỡng vật lý để tập huấn luyện nhất quán
    y = ((X[:, 3] < 2.5) | (X[:, 1] > 88.0) | (X[:, 0] > 38.0)).astype(int)

    indices = rng.permutation(len(y))
    return X[indices], y[indices]


def train_model(X: np.ndarray, y: np.ndarray):
    """Huấn luyện mô hình phân loại Logistic Regression chuẩn hóa z-score."""
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    mean = np.mean(X_train, axis=0)
    std = np.std(X_train, axis=0)
    std[std == 0] = 1.0

    X_train_scaled = (X_train - mean) / std
    X_test_scaled = (X_test - mean) / std

    model = LogisticRegression(C=2.0, max_iter=1000, random_state=42)
    model.fit(X_train_scaled, y_train)

    y_pred = model.predict(X_test_scaled)
    acc = accuracy_score(y_test, y_pred)

    print("\n" + "=" * 60)
    print("=== TINYML MODEL TRAINING EVALUATION (T05 CRITERIA) ===")
    print("=" * 60)
    print(f"Dataset Size         : {len(X)} samples (Train: {len(X_train)}, Test: {len(X_test)})")
    print(f"Overall Accuracy     : {acc * 100:.2f}%")
    print(f"Confusion Matrix     :\n{confusion_matrix(y_test, y_pred)}")
    print("\nClassification Report:\n" + classification_report(y_test, y_pred, target_names=["Safe", "Condensation/Hazard"]))

    weights = model.coef_[0]
    bias = float(model.intercept_[0])

    print(f"Model Learned Weights: {weights}")
    print(f"Model Learned Bias   : {bias:.6f}")
    print(f"Feature Means        : {mean}")
    print(f"Feature Stds         : {std}")
    print("=" * 60)

    return weights, bias, mean, std, acc


def export_c_header(weights: np.ndarray, bias: float, mean: np.ndarray, std: np.ndarray, acc: float, filepath: Path):
    """Xuất mã nguồn C header độc lập phục vụ suy luận trên ESP32-S3 (T04)."""
    filepath.parent.mkdir(parents=True, exist_ok=True)

    feature_names = ["TEMPERATURE_C", "HUMIDITY_RH", "DEW_POINT_C", "DEW_SPREAD_C"]

    c_content = f"""/*
 * tinyml_microclimate_model.h
 * =============================
 * AUTOGENERATED TINYML INFERENCE ENGINE FOR ESP32-S3 (CO3054 - T04 & T05)
 * Generated by: train_tinyml.py
 * Model Type  : Standalone Logistic Regression with Z-score Standardization
 * Accuracy    : {acc * 100:.2f}%
 * Memory Footprint: ~128 bytes RAM, Zero dynamic heap allocation.
 */

#ifndef TINYML_MICROCLIMATE_MODEL_H
#define TINYML_MICROCLIMATE_MODEL_H

#include <math.h>

#ifdef __cplusplus
extern "C" {{
#endif

#define TINYML_NUM_FEATURES 4

static const float TINYML_MEANS[TINYML_NUM_FEATURES] = {{
    {mean[0]:.6f}f, // {feature_names[0]}
    {mean[1]:.6f}f, // {feature_names[1]}
    {mean[2]:.6f}f, // {feature_names[2]}
    {mean[3]:.6f}f  // {feature_names[3]}
}};

static const float TINYML_STDS[TINYML_NUM_FEATURES] = {{
    {std[0]:.6f}f, // {feature_names[0]}
    {std[1]:.6f}f, // {feature_names[1]}
    {std[2]:.6f}f, // {feature_names[2]}
    {std[3]:.6f}f  // {feature_names[3]}
}};

static const float TINYML_WEIGHTS[TINYML_NUM_FEATURES] = {{
    {weights[0]:.6f}f, // Weight for {feature_names[0]}
    {weights[1]:.6f}f, // Weight for {feature_names[1]}
    {weights[2]:.6f}f, // Weight for {feature_names[2]}
    {weights[3]:.6f}f  // Weight for {feature_names[3]}
}};

static const float TINYML_BIAS = {bias:.6f}f;

static inline float tinyml_sigmoid(float z) {{
    if (z > 12.0f) return 1.0f;
    if (z < -12.0f) return 0.0f;
    return 1.0f / (1.0f + expf(-z));
}}

static inline float tinyml_calc_dew_point(float temp_c, float humidity) {{
    const float a = 17.625f;
    const float b = 243.04f;
    float rh_safe = humidity < 1.0f ? 1.0f : (humidity > 100.0f ? 100.0f : humidity);
    float alpha = logf(rh_safe / 100.0f) + (a * temp_c) / (b + temp_c);
    return (b * alpha) / (a - alpha);
}}

/**
 * Predicts condensation / microclimate risk probability on ESP32-S3 (T04).
 * @return Probability between 0.0f (Safe) and 1.0f (High Condensation/Hazard Risk)
 */
static inline float tinyml_predict_condensation_risk(float temp_c, float humidity) {{
    float dew_point = tinyml_calc_dew_point(temp_c, humidity);
    float dew_spread = temp_c - dew_point;
    float inputs[TINYML_NUM_FEATURES] = {{ temp_c, humidity, dew_point, dew_spread }};
    float z = TINYML_BIAS;

    for (int i = 0; i < TINYML_NUM_FEATURES; ++i) {{
        float scaled = (inputs[i] - TINYML_MEANS[i]) / TINYML_STDS[i];
        z += TINYML_WEIGHTS[i] * scaled;
    }}

    return tinyml_sigmoid(z);
}}

static inline const char* tinyml_get_risk_label(float probability) {{
    if (probability >= 0.70f) {{
        return "CRITICAL";
    }} else if (probability >= 0.40f) {{
        return "WARNING";
    }} else {{
        return "SAFE";
    }}
}}

#ifdef __cplusplus
}}
#endif

#endif // TINYML_MICROCLIMATE_MODEL_H
"""

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(c_content)

    print(f"\n[OK] Successfully exported TinyML C header to:\n     -> {filepath.resolve()}\n")


def main():
    print("Collecting and synthesizing microclimate dataset...")
    X, y = generate_synthetic_dataset(num_samples=2500)

    print("Training TinyML Logistic Regression classifier...")
    weights, bias, mean, std, acc = train_model(X, y)

    print("Exporting model to standalone C header for ESP32-S3...")
    export_c_header(weights, bias, mean, std, acc, HEADER_OUTPUT_PATH)
    print("T05 Model Training & Export pipeline completed successfully!")


if __name__ == "__main__":
    main()