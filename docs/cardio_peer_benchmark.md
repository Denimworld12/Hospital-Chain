# Cardiovascular Peer-Dataset Benchmark (Framingham vs. Kaggle `cardio_train`)

## 1. Peer Dataset & Provenance

* **Dataset:** Framingham Heart Study (`data/cardio/framingham_cardiovascular.csv`, $N = 4,240$ patients, 15.19% positive rate)
* **Origin:** NHLBI (US National Institutes of Health) & Boston University Framingham Heart Study cohort
* **Source URL:** [`https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv`](https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv)

### Shared Parameter Mapping with `data/cardio/cardio_train.csv`

| Parameter Category | `cardio_train.csv` | `framingham_cardiovascular.csv` | Clinical Equivalence |
| --- | --- | --- | --- |
| **Demographics** | `age` (days / 365.25) | `age` (years) | Patient age |
| **Biological Sex** | `gender` (1=female, 2=male) | `male` (0=female, 1=male) | Biological sex |
| **Anthropometrics** | `height`, `weight` (via BMI) | `BMI` | Body Mass Index ($\text{kg/m}^2$) |
| **Systolic BP** | `ap_hi` | `sysBP` | Resting systolic blood pressure (mmHg) |
| **Diastolic BP** | `ap_lo` | `diaBP` | Resting diastolic blood pressure (mmHg) |
| **Cholesterol** | `cholesterol` (1/2/3 ordinal) | `totChol` (mg/dL) | Total serum cholesterol |
| **Glucose** | `gluc` (1/2/3 ordinal) | `glucose` (mg/dL) | Fasting blood glucose |
| **Smoking** | `smoke` (0/1) | `currentSmoker`, `cigsPerDay` | Smoking status & intensity |
| **Target** | `cardio` (0/1) | `TenYearCHD` (0/1) | Cardiovascular event / disease |

---

## 2. All 9 Models on Framingham Held-Out Test Split ($N = 848$)

All preprocessing (median imputation, standard scaling, 5-fold stratified grid search, and Youden's J threshold selection) is fit strictly on the training split ($N = 3,392$).

| Model | ROC-AUC | PR-AUC | Accuracy | Balanced Accuracy | Precision | Recall | Specificity | F1-Score | Log Loss | Brier Score | Confusion Matrix [TP, FP, TN, FN] |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| **Logistic Regression** | **0.7005** | **0.2954** | 0.6722 | **0.6413** | 0.2541 | **0.5969** | 0.6857 | **0.3565** | 0.6117 | 0.2110 | `[77, 226, 493, 52]` |
| **Extra Trees** | 0.6933 | 0.2862 | 0.6946 | 0.6354 | 0.2610 | 0.5504 | 0.7204 | 0.3541 | 0.5899 | 0.2012 | `[71, 201, 518, 58]` |
| **Multi-Layer Perceptron** | 0.6876 | 0.2812 | 0.8455 | 0.5113 | 0.4000 | 0.0310 | 0.9917 | 0.0576 | **0.4025** | **0.1223** | `[4, 6, 713, 125]` |
| **Gaussian Naive Bayes** | 0.6755 | 0.2528 | 0.8054 | 0.5322 | 0.2500 | 0.1395 | 0.9249 | 0.1791 | 1.4787 | 0.1788 | `[18, 54, 665, 111]` |
| **Support Vector Machine (RBF)** | 0.6755 | 0.2603 | **0.8479** | 0.5000 | 0.0000 | 0.0000 | **1.0000** | 0.0000 | 0.4031 | 0.1233 | `[0, 0, 719, 129]` |
| **Random Forest** | 0.6668 | 0.2757 | 0.6981 | 0.6089 | 0.2470 | 0.4806 | 0.7371 | 0.3263 | 0.5580 | 0.1886 | `[62, 189, 530, 67]` |
| **Gradient Boosting** | 0.6579 | 0.2405 | 0.8361 | 0.5280 | 0.3438 | 0.0853 | 0.9708 | 0.1366 | 0.4222 | 0.1295 | `[11, 21, 698, 118]` |
| **XGBoost** | 0.6564 | 0.2642 | 0.6710 | 0.5961 | 0.2283 | 0.4884 | 0.7038 | 0.3111 | 0.5852 | 0.2015 | `[63, 213, 506, 66]` |
| **K-Nearest Neighbors** | 0.6081 | 0.2459 | 0.8455 | 0.5209 | **0.4375** | 0.0543 | 0.9875 | 0.0966 | 1.5058 | 0.1320 | `[7, 9, 710, 122]` |

---

## 3. Champion Model Summary

* **Best Model:** `Tuned Logistic Regression` (`C=0.01`, `class_weight="balanced"`, `solver="liblinear"`)
* **5-Fold Stratified CV ROC-AUC:** `0.7325`
* **Test ROC-AUC:** `0.7002` | **PR-AUC:** `0.2986` | **Log Loss:** `0.6203` | **Brier Score:** `0.2148`

| Metric | Default Threshold ($\tau = 0.50$) | CV-Calibrated Youden Threshold ($\tau = 0.5107$) |
| --- | :---: | :---: |
| **Accuracy** | 0.6627 | **0.6769** |
| **Balanced Accuracy** | 0.6389 | **0.6472** |
| **Precision** | 0.2492 | **0.2591** |
| **Recall (Sensitivity)** | 0.6047 | 0.6047 |
| **Specificity** | 0.6732 | **0.6898** |
| **F1-Score** | 0.3529 | **0.3628** |
| **Confusion Matrix [TP, FP, TN, FN]** | `[78, 235, 484, 51]` | `[78, 223, 496, 51]` |

---

## 4. Reference Comparison on `data/cardio/cardio_train.csv`

| Model | ROC-AUC | PR-AUC | Accuracy | Balanced Accuracy | Precision | Recall | Specificity | F1-Score | Log Loss | Brier Score |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **XGBoost** | **0.8029** | 0.7872 | **0.7363** | **0.7358** | 0.7582 | **0.6857** | 0.7858 | **0.7201** | **0.5384** | **0.1797** |
| **Gradient Boosting** | 0.8027 | 0.7884 | 0.7348 | 0.7343 | 0.7565 | 0.6842 | 0.7844 | 0.7186 | 0.5386 | 0.1798 |
| **Random Forest** | 0.8015 | **0.7886** | 0.7319 | 0.7312 | **0.7614** | 0.6673 | **0.7952** | 0.7112 | 0.5410 | 0.1806 |
| **Logistic Regression** | 0.7779 | 0.7597 | 0.7151 | 0.7146 | 0.7321 | 0.6691 | 0.7602 | 0.6991 | 0.5730 | 0.1932 |

## 5. Reproducibility

```sh
python experiments/cardio_peer_benchmark.py
pytest tests/unit/test_cardio_peer_benchmark.py -v
```
