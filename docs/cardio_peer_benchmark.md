# Framingham Teaching-Extract Benchmark (with a separate `cardio_train` reference)

This page reports two **independent** benchmarks that sit side by side:

* 9 classifiers trained and tested on the Framingham teaching extract (target `TenYearCHD`).
* 4 classifiers trained and tested on `data/cardio/cardio_train.csv` (target `cardio`).

No MedChain model, and nothing trained on `cardio_train.csv`, is evaluated on
Framingham, or the other way round. The two targets differ:

* `TenYearCHD` is 10-year **incident** coronary heart disease.
* `cardio` is **present** cardiovascular disease.

The Framingham models also use all 15 Framingham columns, not only the ones that
resemble `cardio_train.csv` columns. So the gap between the two ROC-AUCs below
says nothing about how MedChain's risk model would do on Framingham patients.
This is not a validation of that model.

## 1. Dataset and provenance

* **File:** `data/cardio/framingham_cardiovascular.csv`: 4,240 rows, 15.19% positive.
  It is **not committed**. Fetch it with `python3 data/prepare_framingham.py`, which
  checks the upstream SHA-256 and rewrites the old-Mac `\r` line endings as `\n`
  and `NA` as empty fields.
* **Source:** [`sta210-sp20/datasets`](https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv),
  a Duke STA 210 course repository with no licence.
* **Likely origin:** the columns match the first exam of the NHLBI BioLINCC
  [Framingham teaching dataset](https://biolincc.nhlbi.nih.gov/teaching/). That is an
  inference, not proven. BioLINCC's documentation says teaching datasets were
  anonymised by permutation and random visit selection and are unsuitable for
  publication, so treat these numbers as a teaching exercise.
* **Licence:** unknown (see `data/README.md`).

### Columns that look alike (not equivalent)

| Concept | `cardio_train.csv` | Framingham extract | Difference |
| --- | --- | --- | --- |
| Age | `age` (days) | `age` (years) | Unit only |
| Sex | `gender` (1 = female, 2 = male) | `male` (0/1) | Coding only |
| Body size | `height`, `weight` (BMI derived) | `BMI` | Derived vs given |
| Systolic BP | `ap_hi` | `sysBP` | Same measure |
| Diastolic BP | `ap_lo` | `diaBP` | Same measure |
| Cholesterol | `cholesterol` (1/2/3 ordinal) | `totChol` (mg/dL) | Ordinal vs continuous |
| Glucose | `gluc` (1/2/3 ordinal) | `glucose` (mg/dL) | Ordinal vs continuous |
| Smoking | `smoke` (0/1) | `currentSmoker`, `cigsPerDay` | Framingham adds intensity |
| **Target** | `cardio`: present cardiovascular disease | `TenYearCHD`: 10-year incident CHD | **Different outcomes** |

Framingham also has `education`, `BPMeds`, `prevalentStroke`, `prevalentHyp`,
`diabetes` and `heartRate`, which `cardio_train.csv` lacks; the Framingham models use them.

## 2. Nine models on the Framingham held-out test split (N = 848, 129 positive)

Stratified 80/20 split (seed 42). Median imputation and scaling sit inside each
model's pipeline, so they are fit on the training split (N = 3,392) only. The
95% CI is a percentile bootstrap of test ROC-AUC (2,000 resamples, the same
resamples for every model).

| Model | ROC-AUC | 95% CI | PR-AUC | Brier | Accuracy | Balanced Accuracy | Precision | Recall | Specificity | F1 | Confusion Matrix [TP, FP, TN, FN] |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| Logistic Regression | 0.7005 | 0.6531–0.7451 | 0.2954 | 0.2110 | 0.6722 | 0.6413 | 0.2541 | 0.5969 | 0.6857 | 0.3565 | `[77, 226, 493, 52]` |
| Extra Trees | 0.6933 | 0.6452–0.7381 | 0.2862 | 0.2012 | 0.6946 | 0.6354 | 0.2610 | 0.5504 | 0.7204 | 0.3541 | `[71, 201, 518, 58]` |
| Multi-Layer Perceptron | 0.6876 | 0.6391–0.7352 | 0.2812 | 0.1223 | 0.8455 | 0.5113 | 0.4000 | 0.0310 | 0.9917 | 0.0576 | `[4, 6, 713, 125]` |
| Gaussian Naive Bayes | 0.6755 | 0.6274–0.7200 | 0.2528 | 0.1788 | 0.8054 | 0.5322 | 0.2500 | 0.1395 | 0.9249 | 0.1791 | `[18, 54, 665, 111]` |
| Support Vector Machine (RBF): predicts no CHD for everyone at 0.50 | 0.6755 | 0.6264–0.7211 | 0.2603 | 0.1233 | 0.8479 | 0.5000 | 0.0000 | 0.0000 | 1.0000 | 0.0000 | `[0, 0, 719, 129]` |
| Random Forest | 0.6643 | 0.6143–0.7136 | 0.2732 | 0.1686 | 0.7476 | 0.5840 | 0.2571 | 0.3488 | 0.8192 | 0.2961 | `[45, 130, 589, 84]` |
| Gradient Boosting | 0.6577 | 0.6055–0.7075 | 0.2403 | 0.1295 | 0.8361 | 0.5280 | 0.3438 | 0.0853 | 0.9708 | 0.1366 | `[11, 21, 698, 118]` |
| XGBoost | 0.6541 | 0.6036–0.7025 | 0.2561 | 0.2014 | 0.6745 | 0.5981 | 0.2308 | 0.4884 | 0.7079 | 0.3134 | `[63, 210, 509, 66]` |
| K-Nearest Neighbors | 0.6081 | 0.5561–0.6630 | 0.2459 | 0.1320 | 0.8455 | 0.5209 | 0.4375 | 0.0543 | 0.9875 | 0.0966 | `[7, 9, 710, 122]` |

How to read this table:

* **Rank by ROC-AUC, and read it with its CI.** The test set has only 129
  positives, so the intervals are wide and overlap heavily. Logistic regression is
  about the best, but the order of the top five is within noise.
* **The threshold columns (accuracy to F1, and the confusion matrix) are not
  comparable across rows.** They use a fixed 0.50 cut-off, and the models differ
  in class weighting. Logistic regression, Extra Trees, Random Forest and XGBoost
  weight the rare class up, which pushes their scores towards 0.5. The SVM is
  weighted too, but its scores are recalibrated (`CalibratedClassifierCV`). The
  MLP, naive Bayes, gradient boosting and k-NN are unweighted. A model whose
  scores sit near the 15% base rate predicts almost nobody positive at 0.50, so
  its accuracy and specificity look high.
* **The SVM row is degenerate at 0.50:** it predicts "no CHD" for everyone
  (TP 0, FP 0). Its accuracy is just the majority-class rate, and its specificity
  of 1.0 is not a strength.

## 3. "Best model": tuned logistic regression

The script tunes only two models, logistic regression and XGBoost, by 5-fold
stratified CV ROC-AUC on the training split, and keeps the better of the two. It
does not choose among all nine.

* **Hyperparameters:** `C=0.01`, `class_weight="balanced"`, `solver="liblinear"`
* **5-fold CV ROC-AUC (training split):** 0.7325
* **Test ROC-AUC:** 0.7002 (95% CI 0.6527–0.7453), PR-AUC 0.2986, log loss 0.6203, Brier 0.2148

**Tuning changed nothing.** The untuned logistic regression in §2 scores
0.7005 test ROC-AUC against 0.7002 for the tuned one. On macOS with the same pins,
untuned logistic regression also ranked first by test ROC-AUC with split
seeds 0–4. The tuned model stayed within 0.0025 of it every time. Across those
seeds and seed 42, logistic regression's test ROC-AUC moved between 0.70 and
0.75, more than the gap between the top models.

### Threshold choice

| Metric | Default threshold (τ = 0.50) | Youden threshold (τ = 0.5107) |
| --- | :---: | :---: |
| Accuracy | 0.6627 | 0.6769 |
| Balanced Accuracy | 0.6389 | 0.6472 |
| Precision | 0.2492 | 0.2591 |
| Recall (sensitivity) | 0.6047 | 0.6047 |
| Specificity | 0.6732 | 0.6898 |
| F1 | 0.3529 | 0.3628 |
| Confusion matrix [TP, FP, TN, FN] | `[78, 235, 484, 51]` | `[78, 223, 496, 51]` |

The Youden threshold maximises sensitivity + specificity − 1 on out-of-fold
predictions from the training split. That is **threshold selection, not
calibration**, and here it moves the cut-off by only 0.0107 (12 fewer false
positives).

**The scores are not risk probabilities.** The tuned model uses
`class_weight="balanced"`, which pushes its scores up towards 0.5. Its Brier
score (0.2148) is worse than predicting the 15.2% base rate for everyone
(about 0.129). Use the scores to rank patients, not as a 10-year CHD risk.

## 4. Separate benchmark on `data/cardio/cardio_train.csv`

These 4 models are trained and tested on `cardio_train.csv` alone (stratified
80/20 split, seed 42, unweighted, threshold 0.50). They predict a different
target from §2, so the two tables cannot be compared directly.

| Model | ROC-AUC | 95% CI | PR-AUC | Brier | Accuracy | Balanced Accuracy | Precision | Recall | Specificity | F1 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XGBoost | 0.8028 | 0.7952–0.8100 | 0.7873 | 0.1797 | 0.7346 | 0.7341 | 0.7568 | 0.6830 | 0.7851 | 0.7181 |
| Gradient Boosting | 0.8027 | 0.7951–0.8101 | 0.7884 | 0.1798 | 0.7348 | 0.7343 | 0.7565 | 0.6842 | 0.7844 | 0.7186 |
| Random Forest | 0.8015 | 0.7939–0.8086 | 0.7886 | 0.1806 | 0.7319 | 0.7312 | 0.7614 | 0.6673 | 0.7952 | 0.7112 |
| Logistic Regression | 0.7779 | 0.7700–0.7857 | 0.7597 | 0.1932 | 0.7151 | 0.7146 | 0.7321 | 0.6691 | 0.7602 | 0.6991 |

## 5. Reproducibility

```sh
python3 data/prepare_framingham.py                  # fetch the dataset (not committed)
python experiments/cardio_peer_benchmark.py         # ~20 s; writes experiments/out/cardio_*
pytest tests/unit/test_cardio_peer_benchmark.py -v  # uses a synthetic file if the dataset is absent
```

The committed outputs (`experiments/out/cardio_peer_benchmark.json`,
`cardio_peer_metrics.csv`, `cardio_train_metrics.csv` and the three
`cardio_*.png` plots) were produced on Linux (x86_64, Python 3.12) with the
versions CI pins: numpy 2.2.1, scikit-learn 1.6.0, xgboost 3.4.1 and
matplotlib 3.10.0 (scipy, which CI does not pin, resolved to 1.18.1). A Linux
arm64 run gave byte-identical files, and a second run on the same machine is
repeatable byte for byte. To regenerate them the same way:

```sh
python3 data/prepare_framingham.py
docker run --rm -v "$PWD":/repo -w /repo python:3.12-slim sh -c \
  'pip install -q numpy==2.2.1 scikit-learn==1.6.0 xgboost-cpu==3.4.1 matplotlib==3.10.0 joblib==1.6.0 &&
   python experiments/cardio_peer_benchmark.py'
```

**Tree-model rows vary by platform.** Extra Trees, Random Forest, Gradient
Boosting and XGBoost, on both datasets, can move from one OS or CPU to another,
even with the same versions. For example, on macOS (arm64) the Framingham
Random Forest row gives TP 44 and ROC-AUC 0.6638 instead of 45 and 0.6643, and
Extra Trees gives TP 70 instead of 71. The logistic regression, MLP, naive
Bayes, SVM and k-NN rows and the whole tuned-model block (§3) matched exactly
between macOS and Linux. The PNGs differ byte for byte between macOS and Linux.
